"""
ChromaDB Cloud Service - Vector Storage & Retrieval
With Role-Based User Management and Bucket Organization
"""

import chromadb
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
import hashlib
import time
from config import Config


class ChromaService:
    _instance = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialize()
        return cls._instance
    
    def _initialize(self):
        """Initialize ChromaDB Cloud client"""
        if not Config.CHROMA_API_KEY:
            raise ValueError(
                "CHROMA_API_KEY is required! Please set it in your .env file. "
                "Get your API key from https://www.trychroma.com/"
            )
        
        print(f"Connecting to ChromaDB Cloud...")
        print(f"Tenant: {Config.CHROMA_TENANT}")
        print(f"Database: {Config.CHROMA_DATABASE}")
        
        # Connect to ChromaDB Cloud using CloudClient
        self.client = chromadb.CloudClient(
            tenant=Config.CHROMA_TENANT,
            database=Config.CHROMA_DATABASE,
            api_key=Config.CHROMA_API_KEY
        )
        
        print("Connected to ChromaDB Cloud successfully!")
        
        # Initialize collections
        self._init_collections()
    
    def _init_collections(self):
        """Initialize required collections"""
        # Users collection
        self.users_collection = self.client.get_or_create_collection(
            name="users",
            metadata={"description": "User authentication data with roles"}
        )
        
        # Buckets collection for organizing documents
        self.buckets_collection = self.client.get_or_create_collection(
            name="buckets",
            metadata={"description": "Document buckets for organization"}
        )
        
        # Documents collection
        self.documents_collection = self.client.get_or_create_collection(
            name="documents",
            metadata={"description": "Document metadata and embeddings"}
        )
        
        # Chunks collection for RAG
        self.chunks_collection = self.client.get_or_create_collection(
            name="document_chunks",
            metadata={"description": "Document chunks for RAG retrieval"}
        )
        
        # Conversation history collection for memory
        self.conversations_collection = self.client.get_or_create_collection(
            name="conversation_history",
            metadata={"description": "Persistent conversation memory for context"}
        )
        
        # Chat sessions collection for complete chat history
        self.chat_sessions_collection = self.client.get_or_create_collection(
            name="chat_sessions",
            metadata={"description": "Complete chat session storage"}
        )
        
        print("Collections initialized: users, buckets, documents, document_chunks, conversation_history, chat_sessions")
    
    # ==================== User Operations ====================
    
    def create_user(self, username: str, password_hash: str, email: str = "", 
                    role: str = "admin", admin_id: str = None) -> dict:
        """Create a new user (admin or employee)"""
        user_id = hashlib.sha256(username.encode()).hexdigest()[:16]
        
        existing = self.users_collection.get(ids=[user_id])
        if existing['ids']:
            return {"error": "User already exists"}
        
        metadata = {
            "username": username,
            "password_hash": password_hash,
            "email": email,
            "role": role,
            "created_at": time.time()
        }
        
        if admin_id:
            metadata["admin_id"] = admin_id
        
        self.users_collection.add(
            ids=[user_id],
            documents=[username],
            metadatas=[metadata]
        )
        
        return {"user_id": user_id, "username": username, "role": role}
    
    def get_user(self, username: str) -> dict | None:
        """Get user by username"""
        user_id = hashlib.sha256(username.encode()).hexdigest()[:16]
        result = self.users_collection.get(ids=[user_id])
        
        if result['ids']:
            return {
                "user_id": result['ids'][0],
                "username": result['metadatas'][0]['username'],
                "password_hash": result['metadatas'][0]['password_hash'],
                "email": result['metadatas'][0].get('email', ''),
                "role": result['metadatas'][0].get('role', 'admin'),
                "admin_id": result['metadatas'][0].get('admin_id')
            }
        return None
    
    def get_employees_by_admin(self, admin_id: str) -> list:
        """Get all employees created by a specific admin"""
        results = self.users_collection.get(where={"admin_id": admin_id})
        
        employees = []
        for i, user_id in enumerate(results['ids']):
            employees.append({
                "user_id": user_id,
                "email": results['metadatas'][i].get('email', ''),
                "username": results['metadatas'][i].get('username', ''),
                "created_at": results['metadatas'][i].get('created_at', 0)
            })
        return employees
    
    def delete_employee(self, admin_id: str, employee_id: str) -> bool:
        """Delete an employee (verify admin ownership)"""
        result = self.users_collection.get(ids=[employee_id])
        
        if not result['ids']:
            return False
        
        if result['metadatas'][0].get('admin_id') != admin_id:
            return False
        
        self.users_collection.delete(ids=[employee_id])
        return True
    
    # ==================== Bucket Operations ====================
    
    def create_bucket(self, user_id: str, name: str, description: str = "") -> dict:
        """Create a new bucket for organizing documents"""
        bucket_id = hashlib.sha256(f"{user_id}_{name}_{time.time()}".encode()).hexdigest()[:16]
        
        self.buckets_collection.add(
            ids=[bucket_id],
            documents=[name],
            metadatas=[{
                "user_id": user_id,
                "name": name,
                "description": description,
                "created_at": time.time()
            }]
        )
        
        return {"bucket_id": bucket_id, "name": name}
    
    def get_user_buckets(self, user_id: str) -> list:
        """Get all buckets for a user"""
        results = self.buckets_collection.get(where={"user_id": user_id})
        
        buckets = []
        for i, bucket_id in enumerate(results['ids']):
            # Count documents in this bucket
            doc_count = len(self.documents_collection.get(
                where={"bucket_id": bucket_id}
            )['ids'])
            
            buckets.append({
                "bucket_id": bucket_id,
                "name": results['metadatas'][i]['name'],
                "description": results['metadatas'][i].get('description', ''),
                "doc_count": doc_count,
                "created_at": results['metadatas'][i]['created_at']
            })
        return buckets
    
    def delete_bucket(self, bucket_id: str, user_id: str) -> bool:
        """Delete a bucket and optionally its documents"""
        bucket = self.buckets_collection.get(ids=[bucket_id])
        if not bucket['ids'] or bucket['metadatas'][0]['user_id'] != user_id:
            return False
        
        # Delete bucket
        self.buckets_collection.delete(ids=[bucket_id])
        
        # Update documents to remove bucket_id
        docs = self.documents_collection.get(where={"bucket_id": bucket_id})
        for i, doc_id in enumerate(docs['ids']):
            # Update metadata to remove bucket_id (set to empty)
            meta = docs['metadatas'][i]
            meta['bucket_id'] = ""
            self.documents_collection.update(
                ids=[doc_id],
                metadatas=[meta]
            )
        
        return True
    
    # ==================== Document Operations ====================
    
    def store_document(self, user_id: str, doc_id: str, filename: str, 
                       doc_type: str, content: str, bucket_id: str = "") -> dict:
        """Store document metadata"""
        self.documents_collection.add(
            ids=[doc_id],
            documents=[content[:1000]],  # Store preview
            metadatas=[{
                "user_id": user_id,
                "filename": filename,
                "doc_type": doc_type,
                "bucket_id": bucket_id,
                "content_length": len(content),
                "created_at": time.time()
            }]
        )
        return {"doc_id": doc_id, "filename": filename}
    
    def update_document_bucket(self, doc_id: str, user_id: str, bucket_id: str) -> bool:
        """Move document to a different bucket"""
        doc = self.documents_collection.get(ids=[doc_id])
        if not doc['ids'] or doc['metadatas'][0]['user_id'] != user_id:
            return False
        
        meta = doc['metadatas'][0]
        meta['bucket_id'] = bucket_id
        
        self.documents_collection.update(
            ids=[doc_id],
            metadatas=[meta]
        )
        return True
    
    def get_user_documents(self, user_id: str, bucket_id: str = None) -> list:
        """Get all documents for a user, optionally filtered by bucket"""
        if bucket_id:
            results = self.documents_collection.get(
                where={"$and": [{"user_id": user_id}, {"bucket_id": bucket_id}]}
            )
        else:
            results = self.documents_collection.get(where={"user_id": user_id})
        
        documents = []
        for i, doc_id in enumerate(results['ids']):
            documents.append({
                "doc_id": doc_id,
                "filename": results['metadatas'][i]['filename'],
                "doc_type": results['metadatas'][i]['doc_type'],
                "bucket_id": results['metadatas'][i].get('bucket_id', ''),
                "created_at": results['metadatas'][i]['created_at']
            })
        return documents
    
    def get_document(self, doc_id: str, user_id: str) -> dict | None:
        """Get a single document by ID"""
        doc = self.documents_collection.get(ids=[doc_id])
        if not doc['ids'] or doc['metadatas'][0]['user_id'] != user_id:
            return None
        
        return {
            "doc_id": doc_id,
            "filename": doc['metadatas'][0]['filename'],
            "doc_type": doc['metadatas'][0]['doc_type'],
            "bucket_id": doc['metadatas'][0].get('bucket_id', ''),
            "content_preview": doc['documents'][0],
            "created_at": doc['metadatas'][0]['created_at']
        }
    
    def delete_document(self, doc_id: str, user_id: str) -> bool:
        """Delete a document and its chunks"""
        doc = self.documents_collection.get(ids=[doc_id])
        if not doc['ids'] or doc['metadatas'][0]['user_id'] != user_id:
            return False
        
        self.documents_collection.delete(ids=[doc_id])
        
        chunks = self.chunks_collection.get(where={"doc_id": doc_id})
        if chunks['ids']:
            self.chunks_collection.delete(ids=chunks['ids'])
        
        return True
    
    def clear_all_user_chunks(self, user_id: str) -> int:
        """Clear ALL chunks for a user - useful for cleanup after stale data issues"""
        chunks = self.chunks_collection.get(where={"user_id": user_id})
        if chunks['ids']:
            self.chunks_collection.delete(ids=chunks['ids'])
            return len(chunks['ids'])
        return 0
    
    # ==================== Chunk Operations (RAG) ====================
    
    def store_chunks(self, doc_id: str, user_id: str, chunks: list[dict], bucket_id: str = ""):
        """Store document chunks with embeddings for RAG"""
        if not chunks:
            return
        
        ids = [f"{doc_id}_chunk_{i}" for i in range(len(chunks))]
        documents = [chunk['text'] for chunk in chunks]
        metadatas = [{
            "doc_id": doc_id,
            "user_id": user_id,
            "bucket_id": bucket_id,
            "chunk_index": i,
            "start_char": chunk.get('start', 0),
            "end_char": chunk.get('end', 0)
        } for i, chunk in enumerate(chunks)]
        
        self.chunks_collection.add(
            ids=ids,
            documents=documents,
            metadatas=metadatas
        )
    
    def search_chunks(self, user_id: str, query: str, 
                      doc_ids: list[str] = None, bucket_id: str = None,
                      top_k: int = 5) -> list[dict]:
        """Search for relevant chunks with filtering by bucket or documents"""
        # Build where clause
        if bucket_id:
            where_clause = {
                "$and": [
                    {"user_id": user_id},
                    {"bucket_id": bucket_id}
                ]
            }
        elif doc_ids:
            where_clause = {
                "$and": [
                    {"user_id": user_id},
                    {"doc_id": {"$in": doc_ids}}
                ]
            }
        else:
            where_clause = {"user_id": user_id}
        
        results = self.chunks_collection.query(
            query_texts=[query],
            n_results=top_k,
            where=where_clause
        )
        
        chunks = []
        if results['ids'] and results['ids'][0]:
            for i, chunk_id in enumerate(results['ids'][0]):
                chunks.append({
                    "chunk_id": chunk_id,
                    "text": results['documents'][0][i],
                    "doc_id": results['metadatas'][0][i]['doc_id'],
                    "distance": results['distances'][0][i] if results.get('distances') else 0
                })
        
        return chunks
    
    def get_document_chunks(self, doc_id: str) -> list[dict]:
        """Get all chunks for a specific document"""
        results = self.chunks_collection.get(where={"doc_id": doc_id})
        
        chunks = []
        for i, chunk_id in enumerate(results['ids']):
            chunks.append({
                "chunk_id": chunk_id,
                "text": results['documents'][i],
                "chunk_index": results['metadatas'][i]['chunk_index']
            })
        
        chunks.sort(key=lambda x: x['chunk_index'])
        return chunks
    
    # ==================== Conversation Memory Operations ====================
    
    def store_conversation(self, user_id: str, role: str, content: str, 
                           bucket_id: str = "", chat_id: str = "") -> dict:
        """Store a conversation message for persistent memory"""
        import time
        msg_id = f"{user_id}_{int(time.time() * 1000)}"
        
        self.conversations_collection.add(
            ids=[msg_id],
            documents=[content],
            metadatas=[{
                "user_id": user_id,
                "role": role,  # 'user' or 'assistant'
                "bucket_id": bucket_id,
                "chat_id": chat_id,
                "timestamp": time.time()
            }]
        )
        return {"msg_id": msg_id}
    
    def get_conversation_history(self, user_id: str, bucket_id: str = None, 
                                  limit: int = 20) -> list[dict]:
        """Retrieve conversation history for a user, optionally filtered by bucket"""
        if bucket_id:
            where_clause = {
                "$and": [
                    {"user_id": user_id},
                    {"bucket_id": bucket_id}
                ]
            }
        else:
            where_clause = {"user_id": user_id}
        
        results = self.conversations_collection.get(
            where=where_clause
        )
        
        messages = []
        for i, msg_id in enumerate(results['ids']):
            messages.append({
                "msg_id": msg_id,
                "role": results['metadatas'][i]['role'],
                "content": results['documents'][i],
                "timestamp": results['metadatas'][i]['timestamp'],
                "bucket_id": results['metadatas'][i].get('bucket_id', '')
            })
        
        # Sort by timestamp (newest last) and limit
        messages.sort(key=lambda x: x['timestamp'])
        return messages[-limit:]
    
    def clear_conversation(self, user_id: str, bucket_id: str = None) -> bool:
        """Clear conversation history for a user"""
        if bucket_id:
            where_clause = {
                "$and": [
                    {"user_id": user_id},
                    {"bucket_id": bucket_id}
                ]
            }
        else:
            where_clause = {"user_id": user_id}
        
        results = self.conversations_collection.get(where=where_clause)
        if results['ids']:
            self.conversations_collection.delete(ids=results['ids'])
        return True
    
    # ==================== Chat Session Operations ====================
    
    def save_chat_session(self, user_id: str, chat_id: str, topic: str, 
                          messages: list, bucket_id: str = "") -> dict:
        """Store or update a complete chat session"""
        import json
        
        # Serialize messages to JSON string
        messages_json = json.dumps(messages)
        
        metadata = {
            "user_id": user_id,
            "topic": topic,
            "bucket_id": bucket_id,
            "message_count": len(messages),
            "timestamp": time.time()
        }
        
        # Check if chat exists
        existing = self.chat_sessions_collection.get(ids=[chat_id])
        
        if existing['ids']:
            # Update existing chat
            self.chat_sessions_collection.update(
                ids=[chat_id],
                documents=[messages_json],
                metadatas=[metadata]
            )
        else:
            # Add new chat
            self.chat_sessions_collection.add(
                ids=[chat_id],
                documents=[messages_json],
                metadatas=[metadata]
            )
        
        return {"chat_id": chat_id, "topic": topic}
    
    def get_user_chat_sessions(self, user_id: str) -> list:
        """Get all chat sessions for a user"""
        import json
        
        results = self.chat_sessions_collection.get(where={"user_id": user_id})
        
        sessions = []
        for i, chat_id in enumerate(results['ids']):
            try:
                messages = json.loads(results['documents'][i])
            except:
                messages = []
            
            sessions.append({
                "id": chat_id,
                "topic": results['metadatas'][i].get('topic', 'Chat'),
                "messages": messages,
                "bucket": results['metadatas'][i].get('bucket_id', ''),
                "timestamp": results['metadatas'][i].get('timestamp', 0)
            })
        
        # Sort by timestamp (newest first)
        sessions.sort(key=lambda x: x['timestamp'], reverse=True)
        return sessions
    
    def get_chat_session(self, user_id: str, chat_id: str) -> dict | None:
        """Get a single chat session by ID"""
        import json
        
        result = self.chat_sessions_collection.get(ids=[chat_id])
        
        if not result['ids']:
            return None
        
        # Verify ownership
        if result['metadatas'][0].get('user_id') != user_id:
            return None
        
        try:
            messages = json.loads(result['documents'][0])
        except:
            messages = []
        
        return {
            "id": chat_id,
            "topic": result['metadatas'][0].get('topic', 'Chat'),
            "messages": messages,
            "bucket": result['metadatas'][0].get('bucket_id', ''),
            "timestamp": result['metadatas'][0].get('timestamp', 0)
        }
    
    def delete_chat_session(self, user_id: str, chat_id: str) -> bool:
        """Delete a chat session and all associated conversation history"""
        result = self.chat_sessions_collection.get(ids=[chat_id])
        
        if not result['ids']:
            return False
        
        # Verify ownership
        if result['metadatas'][0].get('user_id') != user_id:
            return False
        
        # Delete the chat session
        self.chat_sessions_collection.delete(ids=[chat_id])
        
        # Also delete all conversation history entries for this chat
        try:
            conv_results = self.conversations_collection.get(
                where={
                    "$and": [
                        {"user_id": user_id},
                        {"chat_id": chat_id}
                    ]
                }
            )
            if conv_results['ids']:
                self.conversations_collection.delete(ids=conv_results['ids'])
                print(f"Deleted {len(conv_results['ids'])} conversation history entries for chat {chat_id}")
        except Exception as e:
            print(f"Warning: Could not delete conversation history for chat {chat_id}: {e}")
        
        return True


# Singleton instance
chroma_service = ChromaService()

