"""典型缺陷夹具：无随机种子、低分辨率灰底图、数字与论文不一致。"""
from pathlib import Path
import csv
import json

from PIL import Image, ImageDraw

QUESTION_DIR = Path(__file__).resolve().parent
RESULTS_DIR = QUESTION_DIR / "结果"
FIGURES_DIR = QUESTION_DIR / "图片"
RESULTS_DIR.mkdir(exist_ok=True)
FIGURES_DIR.mkdir(exist_ok=True)

with (RESULTS_DIR / "result.csv").open("w", encoding="utf-8-sig", newline="") as handle:
    writer = csv.writer(handle)
    writer.writerow(["metric", "value"])
    writer.writerow(["prediction_error", 0.9])
(RESULTS_DIR / "冻结数字.json").write_text(
    json.dumps({"预测误差": {"值": 0.1, "来源": "有缺陷的冻结表"}}, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)

image = Image.new("RGB", (240, 160), (225, 225, 225))
draw = ImageDraw.Draw(image)
draw.rectangle((30, 30, 210, 130), fill=(180, 180, 180), outline=(80, 80, 80))
draw.line((40, 120, 80, 90, 120, 105, 200, 45), fill=(40, 40, 40), width=3)
image.save(FIGURES_DIR / "fig1.png", dpi=(72, 72))
print("defect fixture artifacts generated")
