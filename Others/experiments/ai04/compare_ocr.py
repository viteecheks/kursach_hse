"""Compare backends only on identical inputs, without network or application access."""
import json
from pathlib import Path

from experiment import read


def compare(engines):
    expected={image:h for doc in read("inputs").values() for image,h in doc["images"].items()}
    lines=["# Метрики распознавания","",
           "В дробях указаны число событий и размер подвыборки. Для предупреждений меньшее значение лучше.","",
           "| Движок и режим | Ложный конфликт | Сверка без конфликта | Сверка на исправных | Условия без конфликта | Полнота конфликтов | Точные цитаты на проверке |",
           "|---|---:|---:|---:|---:|---:|---:|"]
    for engine in engines:
        data=read(engine)
        if {n:v["sha256"] for n,v in data["pages"].items()}!=expected:
            raise ValueError("OCR inputs differ")
        stats=read(engine+"/metrics")
        for mode in ("layer","page_text","strip_text","combined"):
            clean=stats["clean"][mode]["counts"]
            cells=[clean[k] for k in ("false_conflict_docs","extra_review_docs","extra_review_intact_docs","present")]
            cells.extend([stats["conflict"][mode]["counts"]["conflict_exact"],
                          stats["check"][mode]["counts"]["quotes"]])
            lines.append("| "+engine+" / "+mode+" | "+" | ".join(f"{a}/{b}" for a,b in cells)+" |")
    print("\n".join(lines))


if __name__=="__main__":
    compare(["vision","tesseract"] if Path("tesseract.json").exists() else ["vision"])
