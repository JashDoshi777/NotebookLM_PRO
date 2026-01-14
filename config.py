import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    # Groq API (Ultra-fast inference) - PRIMARY
    GROQ_API_KEY = os.getenv('GROQ_API_KEY', '')
    GROQ_BASE_URL = 'https://api.groq.com/openai/v1'
    GROQ_MODEL = 'llama-3.3-70b-versatile'  # Current fast model
    
    # OpenRouter API - FALLBACK
    OPENROUTER_API_KEY = os.getenv('OPENROUTER_API_KEY', '')
    OPENROUTER_BASE_URL = 'https://openrouter.ai/api/v1'
    
    # AI Models (OpenRouter fallback)
    MODEL_MAP = {
        'gemma': 'google/gemma-3-4b-it:free',
        'mistral': 'mistralai/mistral-small-3.1-24b-instruct:free',
    }
    
    # Use Groq first, then OpenRouter models
    USE_GROQ = True  # Set to False to use OpenRouter instead
    FALLBACK_ORDER = ['gemma', 'mistral']
    
    # ChromaDB Cloud Configuration
    CHROMA_API_KEY = os.getenv('CHROMA_API_KEY', '')
    CHROMA_TENANT = os.getenv('CHROMA_TENANT', 'default_tenant')
    CHROMA_DATABASE = os.getenv('CHROMA_DATABASE', 'default_database')
    CHROMA_HOST = 'api.trychroma.com'  # ChromaDB Cloud endpoint
    
    # JWT Configuration
    JWT_SECRET = os.getenv('JWT_SECRET', 'your-secret-key-change-in-production')
    JWT_EXPIRY_HOURS = 24
    
    # Upload Configuration
    UPLOAD_FOLDER = os.path.join(os.path.dirname(__file__), 'uploads')
    MAX_CONTENT_LENGTH = 50 * 1024 * 1024  # 50MB max file size
    ALLOWED_EXTENSIONS = {'pdf', 'doc', 'docx', 'ppt', 'pptx', 'xls', 'xlsx', 'txt', 'md', 'png', 'jpg', 'jpeg', 'gif', 'webp'}
    
    # RAG Configuration - Optimized for quality answers on dense documents
    CHUNK_SIZE = 1500  # Larger chunks keep module context together
    CHUNK_OVERLAP = 400  # More overlap to preserve context across boundaries
    TOP_K_RESULTS = 20  # Get more chunks from multi-topic documents
    AI_TEMPERATURE = 0.2  # More focused/accurate
    RELEVANCE_THRESHOLD = 2.0  # Less strict - include more potentially relevant chunks
    MAX_CONVERSATION_HISTORY = 4
    
    # AI settings
    AI_MAX_TOKENS = 3000  # Allow very detailed responses
    AI_TIMEOUT = 45

