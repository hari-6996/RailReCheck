from src.web import create_app

app = create_app()

if __name__ == "__main__":
    print("Open RailReCheck at http://127.0.0.1:5050")
    app.run(host="127.0.0.1", port=5050, debug=False)
