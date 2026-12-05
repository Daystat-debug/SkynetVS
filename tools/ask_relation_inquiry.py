"""One read-only question on the five authorized files of the laboratory Git snapshot."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_relation_inquiry as lab


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("question")
    question=parser.parse_args().question
    with lab.real.workspace() as (root,src):
        answer=lab.lab.investigate(root,question)
        lab.real.check(answer,src)
        print("Лабораторная гипотеза. Ссылки проверены; соответствие вопросу требует проверки.")
        print("Статус исследователя:",answer["state"],answer["reason"] or "",*answer["gaps"])
        for claim in answer["claims"]:
            print(claim["text"])
            for ref in claim["refs"]:
                print(" ",ref["url"])
