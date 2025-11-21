#!/usr/bin/env bash

# YADA launcher script

show_usage() {
    echo "Usage: $0 [OPTIONS]"
    echo ""
    echo "Options:"
    echo "  clean                    Clean YADA session database and cache"
    echo "  --config PATH            Path to config.yaml (default: ~/.yada/config.yaml)"
    echo "  --console-trace          Enable trace output to console (in addition to file)"
    echo "  --log-level LEVEL        Set log level: DEBUG, INFO, WARNING, ERROR (default: INFO)"
    echo "  -h, --help               Show this help message"
    echo ""
    echo "Examples:"
    echo "  $0                                        # Use default config at ~/.yada/config.yaml"
    echo "  $0 --config ./config.yaml                 # Use config from project directory"
    echo "  $0 --console-trace                        # Show traces in console too"
    echo "  $0 --log-level DEBUG                      # Set log level to DEBUG"
    echo "  $0 clean                                  # Clean session database"
}

# Parse command line arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        clean)
            echo "Cleaning YADA session database and cache..."
            rm -rf ~/.yada/*
            find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null
            find . -type f -name "*.pyc" -delete 2>/dev/null
            cp config.yaml ~/.yada
            echo "Session database and cache cleared."
            shift
            ;;
        --config)
            if [ -z "$2" ]; then
                echo "Error: --config requires a path argument"
                exit 1
            fi
            export YADA_CONFIG_FILE="$2"
            shift 2
            ;;
        --console-trace)
            export CONSOLE_TRACE="true"
            shift
            ;;
        --log-level)
            if [ -z "$2" ]; then
                echo "Error: --log-level requires a level argument (DEBUG, INFO, WARNING, ERROR)"
                exit 1
            fi
            export LOG_LEVEL="$2"
            shift 2
            ;;
        -h|--help)
            show_usage
            exit 0
            ;;
        *)
            echo "Error: Unknown option: $1"
            show_usage
            exit 1
            ;;
    esac
done

uv run python ./yada.py

