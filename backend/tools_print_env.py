import sys
import importlib.metadata

def print_env_details():
    """Prints versions of key packages and available primitives for environment diagnosis."""
    
    print("--- Environment Diagnosis ---")
    print(f"Python Version: {sys.version}")
    
    # --- Key Package Versions ---
    print("\n--- Key Package Versions ---")
    packages = [
        "qiskit",
        "qiskit-terra",
        "qiskit-algorithms",
        "qiskit-aer",
        "qiskit-ibm-runtime",
        "qiskit-optimization",
        "numpy",
        "flask",
    ]
    for pkg in packages:
        try:
            version = importlib.metadata.version(pkg)
            print(f"{pkg}: {version}")
        except importlib.metadata.PackageNotFoundError:
            print(f"{pkg}: Not Found")

    # --- Available Primitives ---
    print("\n--- Available Primitives in qiskit.primitives ---")
    try:
        import qiskit.primitives
        primitives = [name for name in dir(qiskit.primitives) if "Sampler" in name or "Estimator" in name]
        if primitives:
            for p in sorted(primitives):
                print(f"- {p}")
        else:
            print("No Sampler or Estimator primitives found.")
    except Exception as e:
        print(f"Could not inspect qiskit.primitives: {e}")

if __name__ == "__main__":
    print_env_details()
