import logging
import sys
from .config import config

def setup_logger(name: str = "tallysis") -> logging.Logger:
    logger = logging.getLogger(name)
    
    # PREVENT DOUBLE LOGGING: Stop messages from passing up to the root logger
    logger.propagate = False
    
    if not logger.handlers:
        logger.setLevel(logging.INFO)
        formatter = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
        )

        # File Handling
        file_handler = logging.FileHandler(config.LOG_FILE_PATH, mode='a', encoding='utf-8')
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

        # Stream Handling (console output)
        stream_handler = logging.StreamHandler(sys.stdout)
        stream_handler.setFormatter(formatter)
        logger.addHandler(stream_handler)

    return logger

logger = setup_logger()