"""
OCR Service - Document Text Extraction via OpenRouter
Handles OCR for images and scanned documents using vision models
with fallback chain for reliability
"""

import requests
import base64
import time
from pathlib import Path
from config import Config


class OCRService:
    def __init__(self):
        self.api_key = Config.OPENROUTER_API_KEY
        self.base_url = Config.OPENROUTER_BASE_URL
        self.model_map = Config.MODEL_MAP
        self.fallback_order = Config.FALLBACK_ORDER
    
    def _encode_image(self, image_path: str) -> str:
        """Encode image to base64"""
        with open(image_path, "rb") as f:
            return base64.b64encode(f.read()).decode('utf-8')
    
    def _get_mime_type(self, file_path: str) -> str:
        """Get MIME type from file extension"""
        ext = Path(file_path).suffix.lower()
        mime_types = {
            '.png': 'image/png',
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg',
            '.gif': 'image/gif',
            '.webp': 'image/webp',
            '.pdf': 'application/pdf'
        }
        return mime_types.get(ext, 'image/png')
    
    def _call_vision_model(self, model_key: str, image_data: str, 
                           mime_type: str, prompt: str) -> dict:
        """Call a vision model via OpenRouter"""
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
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": prompt
                        },
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{mime_type};base64,{image_data}"
                            }
                        }
                    ]
                }
            ],
            "max_tokens": 4096
        }
        
        try:
            response = requests.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=payload,
                timeout=60
            )
            
            if response.status_code == 200:
                data = response.json()
                text = data['choices'][0]['message']['content']
                return {"success": True, "text": text, "model": model_key}
            else:
                return {
                    "success": False, 
                    "error": f"API error: {response.status_code} - {response.text}"
                }
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def extract_text(self, image_path: str) -> dict:
        """
        Extract text from image using OCR with fallback chain
        Tries models in order until one succeeds
        """
        image_data = self._encode_image(image_path)
        mime_type = self._get_mime_type(image_path)
        
        ocr_prompt = """Please extract ALL text from this image. 
Follow these rules:
1. Extract every piece of text you can see, maintaining the original structure
2. Preserve formatting like headers, lists, tables where possible
3. If there are tables, format them clearly
4. If the image contains handwritten text, do your best to transcribe it
5. Return ONLY the extracted text, no commentary or explanations
6. If no text is found, respond with "[No text found in image]"
"""
        
        errors = []
        
        for model_key in self.fallback_order:
            print(f"Attempting OCR with model: {model_key}")
            result = self._call_vision_model(model_key, image_data, mime_type, ocr_prompt)
            
            if result['success']:
                print(f"OCR successful with model: {model_key}")
                return result
            
            errors.append(f"{model_key}: {result['error']}")
            time.sleep(0.5)  # Brief pause between attempts
        
        return {
            "success": False,
            "error": f"All models failed. Errors: {'; '.join(errors)}"
        }
    
    def extract_text_from_pdf_page(self, page_image_data: bytes, 
                                    page_num: int) -> dict:
        """Extract text from a PDF page image"""
        image_data = base64.b64encode(page_image_data).decode('utf-8')
        
        ocr_prompt = f"""Please extract ALL text from this PDF page (page {page_num}).
Follow these rules:
1. Extract every piece of text maintaining the original structure
2. Preserve formatting like headers, paragraphs, lists, tables
3. If there are tables, format them clearly with proper alignment
4. Return ONLY the extracted text, no commentary
5. If no text is found, respond with "[No text found on page {page_num}]"
"""
        
        for model_key in self.fallback_order:
            result = self._call_vision_model(
                model_key, image_data, 'image/png', ocr_prompt
            )
            if result['success']:
                return result
            time.sleep(0.3)
        
        return {"success": False, "error": "All models failed for PDF OCR"}


# Singleton instance
ocr_service = OCRService()
