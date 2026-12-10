import os

os.environ["PRINTER_MODE"] = "dummy"
os.environ["API_KEY"] = "secret"
os.environ["DB_PATH"] = ":memory:"
os.environ["CALLBACK_ALLOW_PRIVATE"] = "1"
