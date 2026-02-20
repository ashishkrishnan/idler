from fastapi import FastAPI, Request
import uvicorn

app = FastAPI(title="Mock LiteLLM Proxy")

@app.get("/health")
async def health():
    return {"status": "ok"}

@app.get("/v1/models")
async def models():
    return {
        "data": [
            {"id": "ollama/llama3"},
            {"id": "ollama/llava"},
            {"id": "openai/gpt-4o-video-preview"},
            {"id": "ollama/mistral"}
        ]
    }

@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    data = await request.json()
    model = data.get("model", "unknown")
    messages = data.get("messages", [])
    
    # Extract prompt (can be string or list for vision)
    content = messages[0].get("content", "") if messages else ""
    content_str = str(content)
    
    print(f"Mock LiteLLM received: model={model}, prompt={content_str[:50]}...")
    
    if "image" in content_str.lower() or "data:image" in content_str:
        resp = f"Mock Vision Response from {model}: I see a cat."
    elif "video" in content_str.lower():
        resp = f"Mock Video Response from {model}: Generated successfully."
    else:
        resp = f"Mock Text Response for {model}: {content_str[:20]}..."
        
    return {
        "id": "chatcmpl-123",
        "object": "chat.completion",
        "created": 1677652288,
        "model": model,
        "choices": [{
            "index": 0,
            "message": {
                "role": "assistant",
                "content": resp,
            },
            "finish_reason": "stop"
        }],
        "usage": {
            "prompt_tokens": 9,
            "completion_tokens": 12,
            "total_tokens": 21
        }
    }

@app.get("/")
async def root():
    return {"status": "Mock LiteLLM is running"}

if __name__ == "__main__":
    # Use standard LiteLLM port
    uvicorn.run(app, host="0.0.0.0", port=4000)
