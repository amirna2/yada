"""Vector-based memory storage using ChromaDB and OpenAI embeddings."""

import logging
import os
from dataclasses import dataclass
from typing import Any, Optional

import chromadb
from openai import OpenAI

from utils.config import YADA_VECTOR_DB, get_settings

logger = logging.getLogger(__name__)


@dataclass
class SearchResult:
    """Represents a single search result from vector memory."""
    text: str
    metadata: dict[str, Any]
    relevance_score: float


class VectorMemory:
    """Manages vector-based long-term memory using ChromaDB.

    This class handles:
    - Embedding text using OpenAI's text-embedding-3-small
    - Storing embeddings in ChromaDB with metadata
    - Semantic search over stored memories
    """

    def __init__(
        self,
        db_path: str = str(YADA_VECTOR_DB),
        collection_name: str = "yada_memory"
    ):
        """Initialize vector memory.

        Args:
            db_path: Path to ChromaDB persistent storage
            collection_name: Name of the collection to use

        Raises:
            RuntimeError: If embeddings capability is not configured
        """
        expanded_path = os.path.expanduser(db_path)
        self.client = chromadb.PersistentClient(path=expanded_path)
        self.collection = self.client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"}  # Use cosine similarity
        )

        # Get embeddings model from settings
        settings = get_settings()
        if "embeddings" not in settings.model_configs:
            raise RuntimeError(
                "Embeddings capability not configured. "
                "Add 'models.embeddings' to config.yaml to enable vector memory."
            )

        embeddings_config = settings.model_configs["embeddings"]
        client_kwargs = {"api_key": embeddings_config.api_key}
        if embeddings_config.base_url:
            client_kwargs["base_url"] = embeddings_config.base_url

        self.openai_client = OpenAI(**client_kwargs)
        self.embedding_model = embeddings_config.model

        logger.info(f"Initialized VectorMemory at {expanded_path}, collection: {collection_name}, model: {self.embedding_model}")

    def embed_text(self, text: str) -> list[float]:
        """Generate embedding for text using configured embeddings model.

        Args:
            text: Text to embed

        Returns:
            Embedding vector as list of floats
        """
        response = self.openai_client.embeddings.create(
            model=self.embedding_model,
            input=text
        )
        return response.data[0].embedding

    def add_chunks(
        self,
        texts: list[str],
        metadatas: list[dict[str, Any]],
        ids: list[str]
    ) -> None:
        """Add text chunks to vector memory with metadata.

        Args:
            texts: List of text chunks to add
            metadatas: List of metadata dicts (one per text)
            ids: List of unique IDs (one per text)
        """
        if not texts:
            logger.warning("add_chunks called with empty texts list")
            return

        if len(texts) != len(metadatas) != len(ids):
            raise ValueError("texts, metadatas, and ids must have same length")

        logger.debug(f"Embedding {len(texts)} chunks...")
        embeddings = [self.embed_text(text) for text in texts]

        logger.debug(f"Adding {len(texts)} chunks to collection...")
        self.collection.add(
            documents=texts,
            embeddings=embeddings,
            metadatas=metadatas,
            ids=ids
        )
        logger.debug(f"Successfully added {len(texts)} chunks")

    def search(
        self,
        query: str,
        top_k: int = 5,
        filters: dict[str, Any] | None = None
    ) -> list[SearchResult]:
        """Search vector memory for relevant chunks.

        Args:
            query: Search query (will be embedded)
            top_k: Number of results to return
            filters: Optional metadata filters (ChromaDB where clause)

        Returns:
            List of SearchResult objects, sorted by relevance
        """
        logger.debug(f"Searching for: '{query}' (top_k={top_k})")

        query_embedding = self.embed_text(query)

        query_params = {
            "query_embeddings": [query_embedding],
            "n_results": top_k
        }

        if filters:
            query_params["where"] = filters

        results = self.collection.query(**query_params)

        # Format results
        search_results = []
        if results['documents'] and results['documents'][0]:
            for doc, metadata, distance in zip(
                results['documents'][0],
                results['metadatas'][0],
                results['distances'][0]
            ):
                # Convert cosine distance to similarity score (0-1 range)
                # ChromaDB returns squared L2 distance for cosine space
                # Lower distance = more similar
                # Convert to similarity: higher = more similar
                relevance_score = 1.0 - (distance / 2.0)  # Normalize to 0-1

                search_results.append(SearchResult(
                    text=doc,
                    metadata=metadata,
                    relevance_score=relevance_score
                ))

        logger.debug(f"Found {len(search_results)} results")
        return search_results

    def delete_by_metadata(self, filters: dict[str, Any]) -> int:
        """Delete chunks matching metadata filters.

        Args:
            filters: Metadata filters (ChromaDB where clause)

        Returns:
            Number of deleted chunks
        """
        # Get IDs of matching documents
        results = self.collection.get(where=filters)
        ids_to_delete = results.get('ids', [])

        if ids_to_delete:
            self.collection.delete(ids=ids_to_delete)
            logger.info(f"Deleted {len(ids_to_delete)} chunks")

        return len(ids_to_delete)

    def count(self) -> int:
        """Return total number of chunks in memory.

        Returns:
            Number of chunks stored
        """
        return self.collection.count()

    def clear_all(self) -> None:
        """Delete all chunks from memory. Use with caution!"""
        self.client.delete_collection(name=self.collection.name)
        self.collection = self.client.get_or_create_collection(
            name=self.collection.name,
            metadata={"hnsw:space": "cosine"}
        )
        logger.warning("Cleared all memory")
