from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.routers import chat, portfolio

app = FastAPI(title="WealthFinancial Agent API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8090",
        "http://127.0.0.1:8090",
        "http://localhost:3333",
        "http://127.0.0.1:3333",
        "https://wealthos.manidmt.es",
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(chat.router)
app.include_router(portfolio.router)


@app.get("/health")
def health():
    return {"status": "ok"}
