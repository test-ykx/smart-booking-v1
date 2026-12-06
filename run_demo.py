import uvicorn


if __name__ == "__main__":
    print("校园场地预约演示：http://127.0.0.1:8000", flush=True)
    uvicorn.run("backend.main:app", host="127.0.0.1", port=8000)
