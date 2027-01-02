# 改修記録

既存の機能を変える作業ごとに 1 ファイル。影響調査で挙がった箇所すべてに「変更する／変更不要（理由）」の判断を残す。人、Claude Code、GitHub Copilot のどれでも、このファイルを読めば続きから作業できる。

```bash
python scripts/change_record.py new 注文日範囲 --target t_order.order_date --target order/search
python scripts/change_record.py update 注文日範囲   # コードを変えた後に調査し直す
python scripts/change_record.py check               # 判断の漏れを調べる
python scripts/change_record.py close 注文日範囲    # 漏れがなければ完了にする
```

- 「判断」と「理由」、「確認結果」は作業した人または AI が書く。段階「高」の「承認」は人だけが書く。
- 途中で引き継ぐときは「次にすること」に、終わったこと、残っていること、分かった注意点を書く。受け取る側には「`docs/changes/<名前>.md` を読んで続きから進めて」とだけ伝える。
- 顧客情報、認証情報、本番データは書かない。
