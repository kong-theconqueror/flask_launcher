from flask import Flask
import json

# Load config
with open("config.json", "r") as f:
    cfg = json.load(f)

app = Flask(__name__)

@app.route("/")
def home():
    return "Flask đang chạy!"

if __name__ == "__main__":
    app.run(
        host=cfg["host"],
        port=cfg["port"],
        debug=cfg["debug"]
    )