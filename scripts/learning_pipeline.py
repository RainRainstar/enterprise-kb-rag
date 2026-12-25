# 学习用脚本：CSV → pandas 清洗 → people_clean.csv → SQLite
# 请在项目根目录运行：python scripts/learning_pipeline.py
import csv
from pathlib import Path

Path("data").mkdir(exist_ok=True)

rows = [
    ["id", "name", "age", "city"],
    ["1", "Alice", "25", "NanJing"],
    ["2", "Jack", "33", "ShangHai"],
    ["3", "Cathy", "", "JiNan"],
]

with open("data/practice_people.csv","w",newline="",encoding="utf-8-sig") as f:
    csv.writer(f).writerows(rows)


import pandas as pd


df = pd.read_csv("data/practice_people.csv")
print("行数，列数:",df.shape)
print("列名:",list(df.columns))
print(df.head())
print("缺失值:\n",df.isnull().sum())




df["age"] = df["age"].fillna(df["age"].mean())

df =df.drop_duplicates()

df["age_group"] = df["age"].apply(lambda x:"30以下" if x < 30 else "30以上")

print(df.groupby("city")["age"].mean())

df.to_csv("data/people_clean.csv",index=False,encoding="utf-8-sig")

print(df)


import sqlite3

conn = sqlite3.connect("data/practice.db")

df.to_sql("people",conn,if_exists="replace",index=False)

cur = conn.execute("select * from people")
print("全部数据：")
for row in cur:
    print(row)

cur = conn.execute("""
    SELECT city, COUNT(*) AS n, AVG(age) AS avg_age
    FROM people
    GROUP BY city
""")
print("\n按城市统计:")
for row in cur:
    print(row)

conn.close()
