import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "agent_platform.runtime:build_app",
        factory=True,
        host="0.0.0.0",
        port=8000,
    )
