from fastapi import FastAPI
from services import alpha, beta

app = FastAPI()


@app.post("/alpha")
def call_alpha():
    return alpha.create("a")


@app.post("/beta")
def call_beta():
    return beta.create("b")


@app.post("/unknown")
def call_unknown(unknown_obj):
    return unknown_obj.create("u")
