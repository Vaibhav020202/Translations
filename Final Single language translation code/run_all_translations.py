import subprocess
import sys
import os

def run_script(script_name, pbip_path, translation_path, scripts_dir):
    """
    Runs a Python translation script with given arguments.
    """
    python_exe = sys.executable  # use current Python interpreter
    script_path = os.path.join(scripts_dir, script_name)

    print(f"\n=== Running {script_name} ===")
    try:
        subprocess.run(
            [python_exe, script_path, pbip_path, translation_path],
            check=True
        )
    except subprocess.CalledProcessError as e:
        print(f"❌ Error while running {script_name}: {e}")
    except FileNotFoundError:
        print(f"❌ Script not found: {script_path}")

def main():
    # --- CONFIGURE PATHS HERE ---
    scripts_dir = r"C:\Users\VaibhavSinglaMAQSoft\Desktop\Translations\Translations"
    pbip_path = r"C:\Users\VaibhavSinglaMAQSoft\Desktop\sample report"
    translation_path = r"C:\Users\VaibhavSinglaMAQSoft\Desktop\Translations\Testing Single Translation Code\translation1.json"

    print("===================================================")
    print(" Running Column, Table, and Measure Translations ")
    print("===================================================")

    # Run scripts in order
    run_script("column_translation.py", pbip_path, translation_path, scripts_dir)
    run_script("table_transalation.py", pbip_path, translation_path, scripts_dir)
    run_script("measure_translation.py", pbip_path, translation_path, scripts_dir)

    print("\n✅ All scripts executed successfully!")

if __name__ == "__main__":
    main()
