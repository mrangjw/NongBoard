"""플랫폼 「STREAMLIT 실행」 버튼 진입점 — 화면 본체는 app/streamlit_app.py"""
import runpy
from pathlib import Path

runpy.run_path(str(Path(__file__).resolve().parent / "app" / "streamlit_app.py"), run_name="__main__")
