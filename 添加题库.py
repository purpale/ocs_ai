# -*- coding: utf-8 -*-
"""
题库追加客户端（配套 bank_server.py 使用）
================================================
向已运行的题库服务器【追加】新题目（不覆盖原有题库）

用法：
  1. 把题库粘贴到下方 NEW_BANK 里，直接运行：
       python append_bank.py

  2. 从文件读取（支持 .json / .txt / .py，内容为 [['题目','A:xx',...,'答案'], ...]）：
       python append_bank.py 新题库.json

  3. 交互式粘贴（不带参数且 NEW_BANK 为空时自动进入）：
       python append_bank.py
       粘贴 [['题目1','A:1111','B:1111','C:1111','D:1111','B'], ...] 后连按两次回车

  4. 常用选项：
       --url http://127.0.0.1:5000   服务器地址
       --no-dedup                    跳过去重，直接追加
       --threshold 0.85              去重判定阈值（题目相似度）
       --dry-run                     只预览，不真正提交
"""
import argparse
import ast
import difflib
import json
import re
import sys

try:
    import requests
except ImportError:
    print("[错误] 缺少 requests 库，请先运行: pip install requests")
    sys.exit(1)

# ==================== 配置 ====================
DEFAULT_URL = "http://127.0.0.1:5000"
DEDUP_THRESHOLD = 0.85   # 题干相似度达到该值视为重复题
TIMEOUT = 10             # 网络超时（秒）

# ==================== 待追加的题库（直接粘贴到这里） ====================
# 格式: [['题目', 'A:选项', 'B:选项', 'C:选项', 'D:选项', '答案'], ...]
NEW_BANK = [
    # 示例（粘贴时删掉这两行）：
    # ['下面是新追加的测试题（）。', 'A:选项一', 'B:选项二', 'C:选项三', 'D:选项四', 'B'],
]


# ==================== 文本处理 ====================
_PUNCT_RE = re.compile(r'[\s，。、；：？！“”‘’()\[\]（）【】{}《》,.:;?!\'"\-—…·\u3000]+')
_QTYPE_RE = re.compile(r'^\s*[\[【(（]\s*(单选题|多选题|判断题|填空题|单选|多选|判断)\s*[\]】)）]\s*')


def normalize(text):
    """题干标准化：去题型标记、空格、标点、转小写"""
    if not text:
        return ""
    t = _QTYPE_RE.sub('', str(text), count=1)
    t = _PUNCT_RE.sub('', t)
    return t.lower()


def load_from_string(s):
    """从字符串解析题库，兼容：标准JSON / Python字面量 / 带前后缀文字"""
    s = s.strip()
    if not s:
        return None
    for parser in (json.loads, ast.literal_eval):
        try:
            data = parser(s)
            if isinstance(data, list):
                return data
        except Exception:
            continue
    # 兜底：从文字中提取 [ ... ] 片段再试
    m = re.search(r'\[.*\]', s, re.S)
    if m:
        for parser in (json.loads, ast.literal_eval):
            try:
                data = parser(m.group(0))
                if isinstance(data, list):
                    return data
            except Exception:
                continue
    return None


def load_from_file(path):
    """从文件读取题库"""
    if not path:
        return None
    if not os.path.exists(path):
        print(f"[错误] 文件不存在: {path}")
        sys.exit(1)
    with open(path, 'r', encoding='utf-8') as f:
        return load_from_string(f.read())


def clean_items(items):
    """清洗：每条至少 [题目, 答案] 两项且非空"""
    cleaned = []
    for it in items:
        if not isinstance(it, (list, tuple)) or len(it) < 2:
            continue
        vals = [str(x).strip() for x in it]
        if vals[0] and vals[-1]:
            cleaned.append(vals)
    return cleaned


def read_from_stdin():
    """交互式粘贴模式：连按两次回车结束"""
    print("请粘贴题库 [['题目','A:xx','B:xx','C:xx','D:xx','答案'], ...]")
    print("粘贴完成后，连按两次回车提交：\n")
    lines = []
    empty_count = 0
    while True:
        try:
            line = input()
        except EOFError:
            break
        if not line.strip():
            empty_count += 1
            if empty_count >= 2:
                break
            continue
        empty_count = 0
        lines.append(line)
    return load_from_string('\n'.join(lines))


# ==================== 去重逻辑 ====================
def dedup(new_items, old_items, threshold=DEDUP_THRESHOLD):
    """
    对比服务器现有题库，把新题分为「真正的新题」和「重复题」。
    判定：规范化后互相包含，或相似度 >= threshold
    """
    old_norms = [normalize(it[0]) for it in old_items if it]
    fresh, dup = [], []
    for it in new_items:
        nt = normalize(it[0])
        is_dup = False
        for ot in old_norms:
            if not (nt and ot):
                continue
            if nt in ot or ot in nt:          # 截断/带前后缀
                is_dup = True
                break
            if difflib.SequenceMatcher(None, nt, ot).ratio() >= threshold:
                is_dup = True
                break
        (dup if is_dup else fresh).append(it)
    return fresh, dup


# ==================== 服务器交互 ====================
def get_remote_bank(url):
    """拉取服务器当前题库"""
    try:
        r = requests.get(f"{url}/bank", params={"full": "1"}, timeout=TIMEOUT)
        r.raise_for_status()
        data = r.json()
        if data.get("code") == 1:
            return data.get("data", [])
        return []
    except Exception as e:
        print(f"[警告] 无法获取服务器现有题库: {e}（将跳过查重）")
        return None


def append_to_server(url, items, mode="append"):
    """提交追加请求，返回服务器响应"""
    try:
        r = requests.post(f"{url}/bank", params={"mode": mode},
                          json=items, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print(f"[错误] 追加失败: {e}")
        return None


# ==================== 主流程 ====================
def main():
    parser = argparse.ArgumentParser(description="题库追加客户端")
    parser.add_argument("file", nargs="?", help="题库文件路径（.json/.txt/.py）")
    parser.add_argument("--url", default=DEFAULT_URL, help=f"服务器地址（默认 {DEFAULT_URL}）")
    parser.add_argument("--no-dedup", action="store_true", help="跳过去重，直接追加")
    parser.add_argument("--threshold", type=float, default=DEDUP_THRESHOLD,
                        help=f"去重相似度阈值（默认 {DEDUP_THRESHOLD}）")
    parser.add_argument("--dry-run", action="store_true", help="只预览不提交")
    args = parser.parse_args()

    print(f"[配置] 服务器: {args.url} | 去重阈值: {args.threshold} | 去重: {'关' if args.no_dedup else '开'}\n")

    # ---------- 第 1 步：获取待追加数据 ----------
    if args.file:
        raw = load_from_file(args.file)
        src = f"文件 {args.file}"
    elif NEW_BANK:
        raw = NEW_BANK
        src = "脚本内置 NEW_BANK"
    else:
        raw = read_from_stdin()
        src = "终端粘贴"

    if not raw:
        print("[错误] 未获取到有效题库数据，退出")
        sys.exit(1)
    items = clean_items(raw)
    if not items:
        print("[错误] 解析后没有合法条目（每条至少需要 [题目, 答案]）")
        sys.exit(1)
    print(f"[数据] 来源: {src} | 解析成功 {len(items)}/{len(raw)} 条\n")

    # ---------- 第 2 步：查重 ----------
    skipped = []
    if not args.no_dedup:
        old = get_remote_bank(args.url)
        if old is not None:
            print(f"[服务器] 当前已有 {len(old)} 题，开始查重...")
            items, skipped = dedup(items, old, args.threshold)
            print(f"[查重] 重复 {len(skipped)} 条（将跳过）| 新题 {len(items)} 条\n")
            for d in skipped[:5]:
                print(f"    重复: {d[0][:45]}...")
            if len(skipped) > 5:
                print(f"    ... 以及另外 {len(skipped) - 5} 条")
            print()
    else:
        print("[查重] 已跳过 (--no-dedup)\n")

    if not items:
        print("[结果] 没有需要追加的新题，全部为重复题，结束。")
        return

    # ---------- 第 3 步：预览 ----------
    print(f"[预览] 即将追加 {len(items)} 条新题：")
    for i, it in enumerate(items[:5], 1):
        print(f"    {i}. {it[0][:45]}...  答案: {it[-1]}")
    if len(items) > 5:
        print(f"    ... 以及另外 {len(items) - 5} 条")
    print()

    if args.dry_run:
        print("[Dry-Run] 仅预览模式，未实际提交。去掉 --dry-run 参数即可真正追加。")
        return

    # ---------- 第 4 步：提交 ----------
    print("[提交] 正在追加到服务器...")
    resp = append_to_server(args.url, items, mode="append")
    if resp and resp.get("code") == 1:
        print(f"[成功] ✓ {resp.get('msg', '')}")
        print(f"[成功] 服务器题库总量: {resp.get('total', '?')} 题")
    else:
        print(f"[失败] ✗ 服务器响应异常: {resp}")
        sys.exit(1)


if __name__ == "__main__":
    main()
