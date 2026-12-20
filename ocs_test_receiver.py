"""
OCS 网课助手 - AI 答题后端 (精简版)
ModelScope DeepSeek-V4-Pro Integration
"""

from flask import Flask, request, jsonify
from openai import OpenAI




app = Flask(__name__)

# 初始化 ModelScope 客户端
client = OpenAI(
    base_url='https://api-inference.modelscope.cn/v1',
    api_key='YOUR_MODELSCOPE_API_KEY'  # 替换为你的 ModelScope API Key,
)


@app.route("/wenti", methods=["GET", "POST"])
def wenti():
    """接收 OCS 请求并调用 AI 获取答案"""
    # 兼容 GET/POST 参数获取
    if request.method == "GET":
        data = request.args.to_dict()
    else:
        data = request.get_json(silent=True) or request.form.to_dict()

    title = data.get("title", "")
    options = data.get("options", "")
    q_type = data.get("type", "")

    # 构建提示词
    prompt = f"请回答以下题目，只给出最终答案选项的内容，不要有类似于“答案是”、“答案：”这样的表述，不要多余解释。\n" \
             f"题型: {q_type}\n" \
             f"题目: {title}\n" \
             f"选项: {options}"
    
    try:
        response = client.chat.completions.create(
            model='deepseek-ai/DeepSeek-V4-Pro-0813',
            messages=[{'role': 'user', 'content': prompt}],
            stream=False
        )
        answer = response.choices[0].message.content.strip()
    except Exception as e:
        print(f"AI请求失败: {str(e)}")
        answer = f"AI请求失败: {str(e)}"

    return jsonify({
        "code": 1,
        "question": title,
        "answer": answer
    })


@app.route("/", methods=["GET"])
def index():
    return "OCS AI Backend Running."


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)