import platform, subprocess, sys, os, re, importlib.metadata as md

def run(cmd):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=20, shell=isinstance(cmd, str))
        return (out.stdout or out.stderr).strip().splitlines()[0] if (out.stdout or out.stderr) else "no output"
    except Exception as e:
        return f"not found ({type(e).__name__})"

def ver(pkg):
    try: return md.version(pkg)
    except md.PackageNotFoundError: return "not installed"

print("=== SYSTEM ===")
print("OS:", platform.system(), platform.release(), platform.version())
print("Processor:", platform.processor() or platform.machine())
try:
    import psutil
    print(f"RAM: {psutil.virtual_memory().total / 1024**3:.1f} GB")
except ImportError:
    print("RAM: install psutil to show (pip install psutil), or check Task Manager > Performance")
print("GPU (NVIDIA):", run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"]))

print("\n=== CORE SOFTWARE ===")
print("Python:", sys.version.split()[0])
print("PostgreSQL client:", run(["psql", "--version"]))
print("Ollama:", run(["ollama", "--version"]))
print("Ollama models:"); print("   ", run("ollama list").replace("\n", "\n    "))

print("\n=== PYTHON PACKAGES ===")
for p in ["PyQt6", "PySide6", "psycopg2", "psycopg2-binary", "psycopg", "SQLAlchemy",
          "pandas", "numpy", "scikit-learn", "joblib", "matplotlib", "pyqtgraph",
          "bcrypt", "argon2-cffi", "passlib", "ollama", "requests", "httpx", "pytest", "reportlab", "openpyxl"]:
    v = ver(p)
    if v != "not installed": print(f"{p:16s} {v}")

print("\n=== WHAT THE APP CODE IMPORTS ===")
keys = {"PyQt6": "UI", "PySide6": "UI", "psycopg2": "DB driver", "psycopg": "DB driver", "sqlalchemy": "DB",
        "matplotlib": "charts", "pyqtgraph": "charts", "QtCharts": "charts",
        "bcrypt": "password hashing", "argon2": "password hashing", "passlib": "password hashing", "hashlib": "hashing",
        "ollama": "LLM", "requests": "HTTP (LLM?)", "httpx": "HTTP (LLM?)", "joblib": "model file",
        "pytest": "testing", "unittest": "testing", "reportlab": "PDF reports", "openpyxl": "Excel"}
found = {}
for root, _, files in os.walk("."):
    if any(s in root for s in (".venv", "venv", "site-packages", "__pycache__", ".git")): continue
    for f in files:
        if f.endswith(".py") and f != "check_environment.py":
            try: text = open(os.path.join(root, f), encoding="utf-8", errors="ignore").read()
            except OSError: continue
            for k, role in keys.items():
                if re.search(rf"^\s*(from|import)\s+[\w.]*{k}", text, re.M | re.I):
                    found.setdefault(f"{k} ({role})", set()).add(f)
for k, fs in sorted(found.items()):
    print(f"{k:32s} used in: {', '.join(sorted(fs))[:100]}")

print("\n=== LLM SETTINGS IN CODE (temperature, options) ===")
for root, _, files in os.walk("."):
    if any(s in root for s in (".venv", "venv", "site-packages", "__pycache__", ".git")): continue
    for f in files:
        if f.endswith(".py") and f != "check_environment.py":
            for i, line in enumerate(open(os.path.join(root, f), encoding="utf-8", errors="ignore"), 1):
                if re.search(r"temperature|num_ctx|top_p|qwen|format\s*=", line):
                    print(f"{f}:{i}: {line.strip()[:110]}")