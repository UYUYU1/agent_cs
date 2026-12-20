# -*- coding: utf-8 -*-
"""把检索到的纸条交给模型，念成带引用的人话（J3 收尾：接生成）。"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

ROOT = Path(__file__).resolve().parent.parent          # agent_cs/
# ① 找 .env：先找 agent_cs/.env，再找老位置 ../python-lab/.env；都没有就只用系统环境变量
for _p in (ROOT / ".env", ROOT.parent / "python-lab" / ".env"):
    if _p.exists():
        load_dotenv(_p)                                # ② 把 key / 地址 / 模型名读进环境变量
        break

client = OpenAI(api_key=os.getenv("DEEPSEEK_API_KEY"),                   # ③ 建一个“寄信窗口”，后面靠它寄单子
                base_url=os.getenv("DEEPSEEK_BASE_URL"))

SYSTEM_PROMPT = (                                                        # ④ 第一块：规矩（每次都原样寄过去）
    "你是售后客服。只准根据下面编号资料回答，不准用资料以外的知识。\n"
    "每句话后面标出你用的资料编号，例如 [S-001]。\n"
    "如果资料里没有提到，就直说“资料里没有提到”，不要猜。"
)


def answer_question(question: str, passages: list[tuple[str, str]]) -> str:
    """passages = [(编号, 纸条文字), ...] → 返回模型念的人话（带 [编号]）。"""
    blocks = "\n".join(f"[{pid}] {text}" for pid, text in passages)      # ⑤ 第二块：纸条，编号是我们亲手写的
    user_msg = f"资料：\n{blocks}\n\n问题：{question}"                 # ⑥ 第三块：问题

    resp = client.chat.completions.create(                              # ⑦ 三块一起寄出去
        model=os.getenv("DEEPSEEK_MODEL"),
        messages=[{"role": "system", "content": SYSTEM_PROMPT},         #    第一块：规矩
                  {"role": "user", "content": user_msg}],               #    第二+三块：纸条、问题
        temperature=0,                                                  #    温度=0，少点自由发挥
    )
    return resp.choices[0].message.content.strip()                      # ⑧ 只取它返回的那句话