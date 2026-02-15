from fastapi import FastAPI, Request
import uvicorn

app = FastAPI()

@app.post("/api/generate")
async def generate(request: Request):
    data = await request.json()
    model = data.get("model", "unknown")
    prompt = data.get("prompt", "")
    
    print(f"Mock Ollama received: model={model}, prompt={prompt}")
    
    if "image" in prompt.lower() or data.get("images"):
        return {"response": "Mock Vision: I see a cat."}
    
    return {"response": f"Mock Response for {model}: {prompt[:20]}..."}

@app.get("/")
async def root():
    return {"status": "ok"}

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=11434)
