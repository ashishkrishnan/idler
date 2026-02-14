import aiohttp
import asyncio
import base64
import logging

class OllamaClient:
    def __init__(self, base_url="http://localhost:11434"):
        self.base_url = base_url.rstrip("/")
        self.timeout = aiohttp.ClientTimeout(total=300) # 5 minutes

    async def check_health(self) -> bool:
        """Fast check if Ollama service is up"""
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=2)) as session:
                async with session.get(f"{self.base_url}") as response:
                    return response.status == 200
        except:
            return False

    async def generate(self, prompt: str, model: str = "llama3") -> str:
        """Generate text/code from a prompt"""
        url = f"{self.base_url}/api/generate"
        payload = {
            "model": model,
            "prompt": prompt,
            "stream": False
        }
        
        try:
            async with aiohttp.ClientSession(timeout=self.timeout) as session:
                async with session.post(url, json=payload) as response:
                    if response.status == 404:
                        return f"Error: Model '{model}' not found. Run 'ollama pull {model}' on the node."
                    
                    if response.status != 200:
                        return f"Error: Ollama returned {response.status}"
                        
                    data = await response.json()
                    return data.get("response", "")
        except asyncio.TimeoutError:
            return "Error: Generation timed out (300s)"
        except Exception as e:
            return f"Error: Failed to connect to Ollama: {e}"

    async def analyze_image(self, image_b64: str, prompt: str, model: str = "llava") -> str:
        """Analyze an image with a vision model"""
        url = f"{self.base_url}/api/generate"
        payload = {
            "model": model,
            "prompt": prompt,
            "images": [image_b64],
            "stream": False
        }

        try:
            async with aiohttp.ClientSession(timeout=self.timeout) as session:
                async with session.post(url, json=payload) as response:
                    if response.status == 404:
                        return f"Error: Vision model '{model}' not found. Run 'ollama pull {model}'."
                    
                    if response.status != 200:
                        return f"Error: Ollama returned {response.status}"
                        
                    data = await response.json()
                    return data.get("response", "")
        except Exception as e:
            return f"Error: Vision analysis failed: {e}"
