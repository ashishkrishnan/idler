import aiohttp
import asyncio
import base64
import logging

class LiteLLMClient:
    def __init__(self, base_url="http://localhost:4000", api_key=""):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = aiohttp.ClientTimeout(total=300) # 5 minutes

    def _get_headers(self):
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def check_health(self) -> bool:
        """Fast check if LiteLLM service is up"""
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=2)) as session:
                async with session.get(f"{self.base_url}/health") as response:
                    return response.status == 200
        except:
            return False

    async def generate(self, prompt: str, model: str) -> str:
        """Generate text/code from a prompt using OpenAI format"""
        url = f"{self.base_url}/v1/chat/completions"
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False
        }
        
        try:
            async with aiohttp.ClientSession(timeout=self.timeout) as session:
                async with session.post(url, json=payload, headers=self._get_headers()) as response:
                    if response.status != 200:
                        err = await response.text()
                        return f"Error: LiteLLM returned {response.status}: {err}"
                        
                    data = await response.json()
                    choices = data.get("choices", [])
                    if choices:
                        return choices[0].get("message", {}).get("content", "")
                    return ""
        except asyncio.TimeoutError:
            return "Error: Generation timed out (300s)"
        except Exception as e:
            return f"Error: Failed to connect to LiteLLM: {e}"

    async def analyze_image(self, image_b64: str, prompt: str, model: str) -> str:
        """Analyze an image with a vision model using OpenAI format"""
        url = f"{self.base_url}/v1/chat/completions"
        
        # Ensure image has data URI scheme if not present
        if not image_b64.startswith("data:image"):
            image_b64 = f"data:image/jpeg;base64,{image_b64}"
            
        payload = {
            "model": model,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": image_b64}}
                ]
            }],
            "stream": False
        }

        try:
            async with aiohttp.ClientSession(timeout=self.timeout) as session:
                async with session.post(url, json=payload, headers=self._get_headers()) as response:
                    if response.status != 200:
                        err = await response.text()
                        return f"Error: LiteLLM returned {response.status}: {err}"
                        
                    data = await response.json()
                    choices = data.get("choices", [])
                    if choices:
                        return choices[0].get("message", {}).get("content", "")
                    return ""
        except Exception as e:
            return f"Error: Vision analysis failed: {e}"

    async def generate_video(self, prompt: str, model: str) -> str:
        """Generate a video using OpenAI format (if supported by LiteLLM)"""
        # Note: LiteLLM handles routing, we just pass the standard format
        return await self.generate(f"[VIDEO REQUEST] {prompt}", model)
