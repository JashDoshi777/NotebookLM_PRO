"""
RAG Service - Retrieval Augmented Generation
Handles:
- Text chunking with overlap
- GraphRAG-based context assembly
- Query processing with AI response generation
"""

import requests
import re
from typing import Optional
from config import Config
from services.chroma_service import chroma_service


class RAGService:
    def __init__(self):
        # Groq API (primary - ultra fast)
        self.groq_api_key = getattr(Config, 'GROQ_API_KEY', '')
        self.groq_base_url = getattr(Config, 'GROQ_BASE_URL', 'https://api.groq.com/openai/v1')
        self.groq_model = getattr(Config, 'GROQ_MODEL', 'llama-3.3-70b-versatile')
        self.use_groq = getattr(Config, 'USE_GROQ', True) and self.groq_api_key
        
        # OpenRouter API (fallback)
        self.api_key = Config.OPENROUTER_API_KEY
        self.base_url = Config.OPENROUTER_BASE_URL
        self.model_map = Config.MODEL_MAP
        self.fallback_order = Config.FALLBACK_ORDER
        
        # RAG settings
        self.chunk_size = Config.CHUNK_SIZE
        self.chunk_overlap = Config.CHUNK_OVERLAP
        self.top_k = Config.TOP_K_RESULTS
        self.temperature = Config.AI_TEMPERATURE
        self.relevance_threshold = Config.RELEVANCE_THRESHOLD
        self.max_history = Config.MAX_CONVERSATION_HISTORY
        self.max_tokens = getattr(Config, 'AI_MAX_TOKENS', 1024)
        self.timeout = getattr(Config, 'AI_TIMEOUT', 15)
    
    def chunk_text(self, text: str) -> list[dict]:
        """
        Split text into overlapping chunks for better retrieval
        Uses sentence-aware chunking for coherence
        """
        # Clean and normalize text
        text = re.sub(r'\n{3,}', '\n\n', text)
        text = text.strip()
        
        if len(text) <= self.chunk_size:
            return [{"text": text, "start": 0, "end": len(text)}]
        
        chunks = []
        sentences = self._split_into_sentences(text)
        
        current_chunk = ""
        current_start = 0
        char_pos = 0
        
        for sentence in sentences:
            sentence_len = len(sentence)
            
            if len(current_chunk) + sentence_len <= self.chunk_size:
                current_chunk += sentence
            else:
                if current_chunk:
                    chunks.append({
                        "text": current_chunk.strip(),
                        "start": current_start,
                        "end": char_pos
                    })
                
                # Start new chunk with overlap
                overlap_start = max(0, len(current_chunk) - self.chunk_overlap)
                current_chunk = current_chunk[overlap_start:] + sentence
                current_start = char_pos - (len(current_chunk) - sentence_len)
            
            char_pos += sentence_len
        
        # Add final chunk
        if current_chunk.strip():
            chunks.append({
                "text": current_chunk.strip(),
                "start": current_start,
                "end": char_pos
            })
        
        return chunks
    
    def _split_into_sentences(self, text: str) -> list[str]:
        """Split text into sentences while preserving delimiters"""
        # Simple sentence splitting
        pattern = r'(?<=[.!?])\s+(?=[A-Z])'
        sentences = re.split(pattern, text)
        return [s + ' ' for s in sentences]
    
    def process_document(self, user_id: str, doc_id: str, content: str, bucket_id: str = ""):
        """
        Process document for RAG:
        1. Chunk the text
        2. Store chunks in ChromaDB
        """
        chunks = self.chunk_text(content)
        chroma_service.store_chunks(doc_id, user_id, chunks, bucket_id)
        return len(chunks)
    
    def _expand_query(self, query: str) -> list[str]:
        """
        Generate query variations for better retrieval.
        Handles module/section number variations and common phrasings.
        """
        queries = [query]
        query_lower = query.lower()
        
        # Map numbers to words for module/section matching
        word_map = {
            '1': 'one', '2': 'two', '3': 'three', '4': 'four', 
            '5': 'five', '6': 'six', '7': 'seven', '8': 'eight',
            '9': 'nine', '10': 'ten', '11': 'eleven', '12': 'twelve'
        }
        
        # Find module/section references and create variations
        import re
        patterns = [
            (r'module\s*(\d+)', 'module'),
            (r'section\s*(\d+)', 'section'),
            (r'chapter\s*(\d+)', 'chapter'),
            (r'part\s*(\d+)', 'part'),
        ]
        
        for pattern, prefix in patterns:
            match = re.search(pattern, query_lower)
            if match:
                num = match.group(1)
                # Add number word version: "module five"
                if num in word_map:
                    queries.append(query_lower.replace(f'{prefix} {num}', f'{prefix} {word_map[num]}'))
                # Add just the module reference: "module 5"
                queries.append(f'{prefix} {num}')
                # Add numbered list format: "5." or "5)"
                queries.append(f'{num}.')
                queries.append(f'{num})')
                break
        
        # Deduplicate and limit
        seen = set()
        unique_queries = []
        for q in queries:
            if q.lower() not in seen:
                seen.add(q.lower())
                unique_queries.append(q)
        
        return unique_queries[:4]  # Max 4 variations
    
    def _build_graph_context(self, chunks: list[dict], 
                             user_id: str) -> list[dict]:
        """
        Build graph-based context from retrieved chunks
        Expands context by including related chunks and document metadata
        """
        enhanced_chunks = []
        seen_docs = set()
        
        for chunk in chunks:
            doc_id = chunk['doc_id']
            
            # Get document metadata if not seen
            if doc_id not in seen_docs:
                seen_docs.add(doc_id)
                
                # Get adjacent chunks for context
                all_doc_chunks = chroma_service.get_document_chunks(doc_id)
                
                # Find current chunk index
                chunk_id = chunk['chunk_id']
                current_idx = None
                
                for i, c in enumerate(all_doc_chunks):
                    if c['chunk_id'] == chunk_id:
                        current_idx = i
                        break
                
                # Include surrounding chunks for graph context
                if current_idx is not None:
                    start_idx = max(0, current_idx - 1)
                    end_idx = min(len(all_doc_chunks), current_idx + 2)
                    
                    for i in range(start_idx, end_idx):
                        if all_doc_chunks[i]['chunk_id'] != chunk_id:
                            enhanced_chunks.append({
                                **all_doc_chunks[i],
                                'doc_id': doc_id,
                                'is_context': True
                            })
            
            enhanced_chunks.append({**chunk, 'is_context': False})
        
        return enhanced_chunks
    
    def _call_ai_model(self, model_key: str, messages: list[dict]) -> dict:
        """Call AI model via OpenRouter"""
        model_id = self.model_map.get(model_key)
        if not model_id:
            return {"success": False, "error": f"Unknown model: {model_key}"}
        
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "http://localhost:5000",
            "X-Title": "NotebookLM Clone"
        }
        
        payload = {
            "model": model_id,
            "messages": messages,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature
        }
        
        try:
            response = requests.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=payload,
                timeout=self.timeout
            )
            
            if response.status_code == 200:
                data = response.json()
                text = data['choices'][0]['message']['content']
                return {"success": True, "response": text, "model": model_key}
            else:
                return {
                    "success": False,
                    "error": f"API error: {response.status_code}"
                }
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def _call_ai_model_streaming(self, model_key: str, messages: list[dict]):
        """Call AI model with streaming - yields text chunks as they arrive"""
        model_id = self.model_map.get(model_key)
        if not model_id:
            yield {"error": f"Unknown model: {model_key}"}
            return
        
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "http://localhost:5000",
            "X-Title": "NotebookLM Clone"
        }
        
        payload = {
            "model": model_id,
            "messages": messages,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "stream": True
        }
        
        try:
            response = requests.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=payload,
                timeout=self.timeout,
                stream=True
            )
            
            if response.status_code == 200:
                for line in response.iter_lines():
                    if line:
                        line_text = line.decode('utf-8')
                        if line_text.startswith('data: '):
                            data_str = line_text[6:]
                            if data_str.strip() == '[DONE]':
                                break
                            try:
                                import json
                                data = json.loads(data_str)
                                delta = data.get('choices', [{}])[0].get('delta', {})
                                content = delta.get('content', '')
                                if content:
                                    yield {"chunk": content, "model": model_key}
                            except:
                                pass
            else:
                yield {"error": f"API error: {response.status_code}"}
        except Exception as e:
            yield {"error": str(e)}
    
    def _call_groq_streaming(self, messages: list[dict]):
        """Call Groq API with streaming - ultra fast inference"""
        if not self.groq_api_key:
            print("[GROQ] No API key configured")
            yield {"error": "Groq API key not configured"}
            return
        
        print(f"[GROQ] Calling model: {self.groq_model}")
        
        headers = {
            "Authorization": f"Bearer {self.groq_api_key}",
            "Content-Type": "application/json"
        }
        
        payload = {
            "model": self.groq_model,
            "messages": messages,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "stream": True
        }
        
        try:
            import time
            start = time.time()
            response = requests.post(
                f"{self.groq_base_url}/chat/completions",
                headers=headers,
                json=payload,
                timeout=10,  # Faster timeout
                stream=True
            )
            
            print(f"[GROQ] Response status: {response.status_code} in {time.time()-start:.2f}s")
            
            if response.status_code == 200:
                for line in response.iter_lines():
                    if line:
                        line_text = line.decode('utf-8')
                        if line_text.startswith('data: '):
                            data_str = line_text[6:]
                            if data_str.strip() == '[DONE]':
                                break
                            try:
                                import json
                                data = json.loads(data_str)
                                delta = data.get('choices', [{}])[0].get('delta', {})
                                content = delta.get('content', '')
                                if content:
                                    yield {"chunk": content, "model": "groq"}
                            except:
                                pass
            else:
                print(f"[GROQ] Error: {response.text[:200]}")
                yield {"error": f"Groq API error: {response.status_code}"}
        except Exception as e:
            print(f"[GROQ] Exception: {e}")
            yield {"error": str(e)}
    
    def query(self, user_id: str, query: str, 
              doc_ids: list[str] = None,
              bucket_id: str = None,
              conversation_history: list[dict] = None) -> dict:
        """
        Process a RAG query:
        1. Search for relevant chunks (optionally filtered by bucket)
        2. Filter by relevance threshold
        3. Build graph context
        4. Load persistent conversation memory
        5. Generate AI response
        6. Store conversation in memory
        """
        # Step 1: Retrieve relevant chunks
        chunks = chroma_service.search_chunks(
            user_id=user_id,
            query=query,
            doc_ids=doc_ids,
            bucket_id=bucket_id,
            top_k=self.top_k
        )
        
        # Step 2: Filter chunks by relevance threshold (lower distance = more relevant)
        # If threshold filters everything, use original chunks
        relevant_chunks = [
            chunk for chunk in chunks 
            if chunk.get('distance', 0) < self.relevance_threshold
        ]
        
        # Fallback: if threshold is too strict, use top chunks anyway
        if not relevant_chunks and chunks:
            relevant_chunks = chunks[:5]  # Use top 5 most relevant
        
        if not relevant_chunks:
            # Store user question even if no answer
            chroma_service.store_conversation(
                user_id=user_id, 
                role="user", 
                content=query, 
                bucket_id=bucket_id or ""
            )
            no_info_response = "I don't have any relevant information in your documents to answer this question. Please upload some documents first or ask about a topic covered in your uploaded documents."
            chroma_service.store_conversation(
                user_id=user_id, 
                role="assistant", 
                content=no_info_response, 
                bucket_id=bucket_id or ""
            )
            return {
                "success": True,
                "response": no_info_response,
                "sources": []
            }
        
        # Step 3: Skip graph expansion for speed - use chunks directly
        enhanced_chunks = [{'doc_id': c['doc_id'], 'text': c['text'], 'is_context': False} for c in relevant_chunks]
        
        # Step 4: Prepare context for AI with document sources
        context_parts = []
        sources = {}  # doc_id -> filename mapping
        
        for chunk in enhanced_chunks:
            doc_id = chunk['doc_id']
            # Get document filename for source attribution
            if doc_id not in sources:
                doc_info = chroma_service.get_document(doc_id, user_id)
                sources[doc_id] = doc_info['filename'] if doc_info else doc_id
            
            # Include source in context for better attribution
            source_label = f"[Source: {sources[doc_id]}]"
            context_parts.append(f"{source_label}\n{chunk['text']}")
        
        context = "\n\n---\n\n".join(context_parts)
        
        # Step 5: Build messages with strict accuracy prompt
        system_prompt = """You are NoteAI, a document analysis assistant. You MUST follow these rules strictly:

**CRITICAL ACCURACY RULES:**
1. ONLY answer using information from the DOCUMENT CONTEXT provided below
2. NEVER use external knowledge, training data, or make assumptions
3. NEVER mix information from different topics or sources incorrectly
4. If the answer is NOT in the documents, say: "This information is not found in your documents."
5. Quote or paraphrase directly from the document context

**Formatting:**
- Use **bold** for key terms
- Use numbered lists for steps or sequences
- Be concise but complete

You are answering questions about the user's uploaded documents ONLY."""
        
        messages = [{"role": "system", "content": system_prompt}]
        
        # Step 6: Load minimal conversation history for speed
        stored_history = chroma_service.get_conversation_history(
            user_id=user_id,
            bucket_id=bucket_id,
            limit=self.max_history
        )
        
        # Add only last 4 messages for context (speed optimized)
        for msg in stored_history[-4:]:
            messages.append({
                "role": msg['role'],
                "content": msg['content']
            })
        
        # Also add any session-based conversation history if provided
        if conversation_history:
            for msg in conversation_history[-6:]:
                # Avoid duplicates
                if msg not in messages:
                    messages.append(msg)
        
        # Add current query with context
        user_message = f"""Based on the following document excerpts, please answer my question accurately.

DOCUMENT CONTEXT:
{context}

MY QUESTION: {query}

Remember: Only use information from the above context. If the answer is not in the context, say so clearly."""
        
        messages.append({"role": "user", "content": user_message})
        
        # Step 7: Generate response with fallback
        for model_key in self.fallback_order:
            result = self._call_ai_model(model_key, messages)
            
            if result['success']:
                # Step 8: Store conversation in persistent memory
                chroma_service.store_conversation(
                    user_id=user_id,
                    role="user",
                    content=query,
                    bucket_id=bucket_id or ""
                )
                chroma_service.store_conversation(
                    user_id=user_id,
                    role="assistant",
                    content=result['response'],
                    bucket_id=bucket_id or ""
                )
                
                return {
                    "success": True,
                    "response": result['response'],
                    "model": result['model'],
                    "sources": list(sources.keys()),
                    "source_files": list(sources.values()),
                    "chunks_used": len(enhanced_chunks),
                    "chunks_filtered": len(chunks) - len(relevant_chunks)
                }
        
        return {
            "success": False,
            "error": "All AI models failed to generate a response"
        }
    
    def query_stream(self, user_id: str, query: str, 
                     doc_ids: list[str] = None,
                     bucket_id: str = None,
                     chat_id: str = ""):
        """
        Streaming version of query - yields response chunks as they arrive.
        Returns generator for SSE streaming.
        """
        import time
        
        # Step 1: Expand query for better retrieval (handles "module 5" -> "module five", etc.)
        expanded_queries = self._expand_query(query)
        print(f"[DEBUG] Query expansion: {expanded_queries}")
        
        # Step 2: Retrieve chunks using all query variations and merge unique results
        t1 = time.time()
        all_chunks = []
        seen_chunk_ids = set()
        
        for q in expanded_queries:
            chunks = chroma_service.search_chunks(
                user_id=user_id,
                query=q,
                doc_ids=doc_ids,
                bucket_id=bucket_id,
                top_k=self.top_k
            )
            for chunk in chunks:
                chunk_id = chunk.get('chunk_id', chunk['text'][:50])
                if chunk_id not in seen_chunk_ids:
                    seen_chunk_ids.add(chunk_id)
                    all_chunks.append(chunk)
        
        # Sort by relevance (distance) and limit
        all_chunks.sort(key=lambda x: x.get('distance', 0))
        chunks = all_chunks[:self.top_k]
        
        print(f"[TIMING] ChromaDB search with expansion: {time.time()-t1:.2f}s")
        
        # Debug: Show what chunks we're getting
        print(f"[DEBUG] Retrieved {len(chunks)} unique chunks from {len(expanded_queries)} queries:")
        for i, c in enumerate(chunks[:5]):  # Show first 5
            print(f"  Chunk {i+1} (dist={c.get('distance', 0):.3f}): {c['text'][:100]}...")
        
        # Step 3: Filter chunks - now with higher threshold
        relevant_chunks = [
            chunk for chunk in chunks 
            if chunk.get('distance', 0) < self.relevance_threshold
        ]
        
        # Fallback: if threshold is too strict, use more top chunks
        if not relevant_chunks and chunks:
            relevant_chunks = chunks[:8]  # Increased from 3 to 8
        
        if not relevant_chunks:
            yield {"type": "error", "content": "No relevant documents found. Please upload documents first."}
            return
        
        # Step 3: Build context with proper section labels
        t2 = time.time()
        context_parts = []
        sources = {}
        
        for i, chunk in enumerate(relevant_chunks, 1):
            doc_id = chunk['doc_id']
            sources[doc_id] = chunk.get('filename', 'Document')
            # Add section label for clarity
            section = f"[Section {i}]\n{chunk['text']}"
            context_parts.append(section)
        
        context = "\n\n" + "="*50 + "\n\n".join(context_parts)
        print(f"[TIMING] Context build: {time.time()-t2:.2f}s")
        print(f"[DEBUG] Context length: {len(context)} chars, chunks: {len(relevant_chunks)}")
        
        # Send sources first
        yield {"type": "sources", "sources": list(sources.keys()), "source_files": list(sources.values())}
        
        # Step 4: Build messages with comprehensive prompt
        system_prompt = """You are NoteAI, a document analysis assistant. Your task is to analyze document content and provide comprehensive answers.

When answering:
1. Extract ALL relevant information from the document sections provided
2. Include specific numbers, amounts, dates, names, and addresses exactly as written
3. Organize information with clear headers and bullet points
4. Cover all important points mentioned in the documents
5. Be thorough - don't skip any relevant details"""
        
        messages = [{"role": "system", "content": system_prompt}]
        
        user_message = f"""I have extracted the following sections from my documents:

{context}

Question: {query}

Please provide a comprehensive answer covering all relevant information from the document sections above. Include all specific numbers, names, dates, and important details."""
        
        messages.append({"role": "user", "content": user_message})
        
        # Step 6: Stream the response - Try Groq first (ultra fast), then OpenRouter
        full_response = ""
        model_used = None
        
        # Try Groq first if available
        if self.use_groq:
            for chunk_data in self._call_groq_streaming(messages):
                if "error" in chunk_data:
                    break  # Fall through to OpenRouter
                if "chunk" in chunk_data:
                    full_response += chunk_data["chunk"]
                    model_used = chunk_data["model"]
                    yield {"type": "chunk", "content": chunk_data["chunk"]}
        
        # Fallback to OpenRouter if Groq didn't work
        if not full_response:
            for model_key in self.fallback_order:
                had_response = False
                for chunk_data in self._call_ai_model_streaming(model_key, messages):
                    if "error" in chunk_data:
                        break
                    if "chunk" in chunk_data:
                        had_response = True
                        full_response += chunk_data["chunk"]
                        model_used = chunk_data["model"]
                        yield {"type": "chunk", "content": chunk_data["chunk"]}
                
                if had_response:
                    break
        
        if full_response:
            # Store conversation with chat_id for proper linking
            chroma_service.store_conversation(user_id, "user", query, bucket_id or "", chat_id)
            chroma_service.store_conversation(user_id, "assistant", full_response, bucket_id or "", chat_id)
            yield {"type": "done", "model": model_used}
        else:
            yield {"type": "error", "content": "Failed to generate response"}
    
    def clear_memory(self, user_id: str, bucket_id: str = None) -> bool:
        """Clear conversation memory for a user"""
        return chroma_service.clear_conversation(user_id, bucket_id)
    
    def generate_summary(self, content: str, filename: str = "") -> dict:
        """
        Generate a short summary (2-3 sentences) of the document content.
        Uses AI with fallback chain for reliability.
        """
        # Truncate content if too long (use first ~4000 chars for summary)
        truncated_content = content[:4000] if len(content) > 4000 else content
        
        summary_prompt = f"""Please provide a concise 2-3 sentence summary of the following document.
Focus on the main topic, key points, and purpose of the document.
Do not include any preamble like "This document..." - just state the summary directly.

Document: {filename}
Content:
{truncated_content}

Summary:"""
        
        messages = [
            {"role": "system", "content": "You are a document summarization assistant. Provide brief, accurate summaries in 2-3 sentences."},
            {"role": "user", "content": summary_prompt}
        ]
        
        # Try each model in fallback order
        for model_key in self.fallback_order:
            result = self._call_ai_model(model_key, messages)
            if result['success']:
                return {
                    "success": True,
                    "summary": result['response'].strip(),
                    "model": result['model']
                }
        
        return {
            "success": False,
            "error": "Failed to generate summary with all models",
            "summary": f"Document: {filename}"  # Fallback summary
        }


# Singleton instance
rag_service = RAGService()

