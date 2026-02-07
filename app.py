from fastapi import FastAPI
from service import getStockData, getDividendPayout

app = FastAPI(title="stock Analysis API")

@app.get("/stock/{symbol}")
def getStock(symbol: str):
    return getStockData(symbol)

@app.get("/dividend_payout/{symbol}")
def getPayout(symbol: str):
    return getDividendPayout(symbol)

@app.get("/health")
def health():
    return {"status": "ok"}