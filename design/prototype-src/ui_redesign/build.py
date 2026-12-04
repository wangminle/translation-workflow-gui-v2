"""一键生成新版 UI 设计稿 SVG：python3 design/prototype-src/ui_redesign/build.py [页面代号...]"""
import importlib, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
OUT = HERE.parents[1] / "plans" / "ui-redesign"
OUT.mkdir(parents=True, exist_ok=True)

PAGES = [
    ("00", "p00_system", "00-设计语言与配色规范"),
    ("01", "p01_home", "01-审校计划首页"),
    ("02", "p02_workspace", "02-对照工作区"),
    ("03", "p03_wizard", "03-核定落稿向导"),
    ("04", "p04_release", "04-核定与发布门禁"),
    ("05", "p05_observe", "05-审计与注意力观测"),
    ("06", "p06_states", "06-关键交互状态与流转"),
]

if __name__ == "__main__":
    want = set(sys.argv[1:])
    for code, mod, name in PAGES:
        if want and code not in want:
            continue
        try:
            m = importlib.import_module(mod)
        except ModuleNotFoundError as e:
            if e.name == mod:
                continue
            raise
        path = OUT / f"{name}.svg"
        h = m.build(path)
        print(code, path.name, h)
