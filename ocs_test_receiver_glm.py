from flask import Flask, request, jsonify
import pyautogui
import pyperclip
import io
import base64
import os
from PIL import Image
import time
import platform
import struct



IMAGE_SAVE_DIR = "received_images"
os.makedirs(IMAGE_SAVE_DIR, exist_ok=True)


def copy_image_to_clipboard_windows(image_bytes):
    """
    将图片字节流复制到系统剪切板（Windows）- 修复版
    修复要点：
    1. 手动构造 BITMAPINFOHEADER，避免依赖 PIL BMP 头部
    2. 处理行对齐（stride padding to 4 bytes）
    3. 处理 bottom-up 行序（BMP 规范）
    4. 同时设置 PNG 格式，提高现代应用兼容性
    """
    try:
        import win32clipboard
        
        # ========== 第 1 步：验证图片数据 ==========
        try:
            img = Image.open(io.BytesIO(image_bytes))
            img.load()  # 强制加载，尽早发现损坏
        except Exception as e:
            raise ValueError(f"图片解码失败: {e}")
        
        print(f"[剪贴板] 原始图片信息: mode={img.mode}, size={img.size}, format={img.format}")
        
        # ========== 第 2 步：转换为 RGB 24-bit ==========
        # 关键：必须显式转为 RGB，避免 alpha 通道被误处理
        if img.mode != "RGB":
            # 处理 P 模式（调色板）需要先转 RGBA 再转 RGB
            if img.mode in ("P", "PA"):
                img = img.convert("RGBA")
            # 处理 LA / RGBA / 其他模式
            if img.mode in ("RGBA", "LA", "P"):
                # 用白色背景合成，避免透明部分变黑
                background = Image.new("RGB", img.size, (255, 255, 255))
                if img.mode in ("RGBA", "LA", "P"):
                    img_rgba = img.convert("RGBA")
                    background.paste(img_rgba, mask=img_rgba.split()[3])
                img = background
            else:
                img = img.convert("RGB")
        
        width, height = img.size
        print(f"[剪贴板] 转换后: mode={img.mode}, size=({width}x{height})")
        
        # ========== 第 3 步：手动构造 DIB 数据 ==========
        # BMP 规范：每行字节数必须是 4 的倍数
        bytes_per_pixel = 3  # RGB = 3 bytes
        row_stride = (width * bytes_per_pixel + 3) & ~3  # 向上取整到 4 的倍数
        pixel_data_size = row_stride * height
        
        # 手动构造 BITMAPINFOHEADER（40 字节）
        bi_header = struct.pack(
            '<IiiHHIIiiII',
            40,               # biSize (BITMAPINFOHEADER 大小)
            width,            # biWidth
            height,           # biHeight (正数 = bottom-up)
            1,                # biPlanes (必须为 1)
            24,               # biBitCount (24-bit RGB)
            0,                # biCompression = BI_RGB (无压缩)
            pixel_data_size,  # biSizeImage
            0,                # biXPelsPerMeter
            0,                # biYPelsPerMeter
            0,                # biClrUsed
            0                 # biClrImportant
        )
        
        # 获取原始像素数据
        raw_pixels = img.tobytes()  # top-down RGB 数据
        
        # 构造像素数据（bottom-up + 行对齐）
        rows = []
        padding = row_stride - (width * bytes_per_pixel)
        padding_bytes = b'\x00' * padding if padding > 0 else b''
        
        # BMP DIB 规范：行从下到上
        for y in range(height - 1, -1, -1):
            row_start = y * width * bytes_per_pixel
            row = raw_pixels[row_start:row_start + width * bytes_per_pixel]
            rows.append(row + padding_bytes)
        
        pixel_data = b''.join(rows)
        
        # 完整 DIB = BITMAPINFOHEADER + Pixel Data
        dib_data = bi_header + pixel_data
        
        # ========== 第 4 步：写入剪贴板（多格式） ==========
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            
            # 设置 CF_DIB（兼容大多数应用）
            win32clipboard.SetClipboardData(win32clipboard.CF_DIB, dib_data)
            print(f"[剪贴板] CF_DIB 已设置 ({len(dib_data)} 字节)")
            
            # 同时设置 PNG 格式（现代应用优先识别）
            try:
                CF_PNG = win32clipboard.RegisterClipboardFormat("PNG")
                win32clipboard.SetClipboardData(CF_PNG, image_bytes)
                print(f"[剪贴板] PNG 格式已设置 ({len(image_bytes)} 字节)")
            except Exception as e:
                print(f"[剪贴板] PNG 格式设置失败（非致命）: {e}")
            
            # 同时设置 CF_DIBV5（更高级的 DIB 版本）
            try:
                CF_DIBV5 = win32clipboard.RegisterClipboardFormat("CF_DIBV5")
                win32clipboard.SetClipboardData(CF_DIBV5, dib_data)
                print(f"[剪贴板] CF_DIBV5 已设置")
            except Exception as e:
                print(f"[剪贴板] CF_DIBV5 设置失败（非致命）: {e}")
            
        finally:
            win32clipboard.CloseClipboard()
        
        return True
        
    except ImportError:
        print("[错误] pywin32 未安装，请运行: pip install pywin32")
        return False
    except Exception as e:
        import traceback
        print(f"[剪贴板] 复制失败: {e}")
        traceback.print_exc()
        return False


def copy_image_to_clipboard_mac(image_bytes):
    """macOS 剪贴板"""
    import subprocess, tempfile
    try:
        with tempfile.NamedTemporaryFile(suffix='.png', delete=False) as tmp:
            tmp.write(image_bytes)
            tmp_path = tmp.name
        script = f'set the clipboard to (read (POSIX file "{tmp_path}") as «class PNGf»)'
        subprocess.run(['osascript', '-e', script], check=True)
        os.unlink(tmp_path)
        return True
    except Exception as e:
        print(f"[macOS剪贴板] 失败: {e}")
        return False


def copy_image_to_clipboard_linux(image_bytes):
    """Linux 剪贴板"""
    import subprocess, tempfile
    try:
        with tempfile.NamedTemporaryFile(suffix='.png', delete=False) as tmp:
            tmp.write(image_bytes)
            tmp_path = tmp.name
        subprocess.run(['xclip', '-selection', 'clipboard', 
                       '-t', 'image/png', '-i', tmp_path], check=True)
        os.unlink(tmp_path)
        return True
    except Exception as e:
        print(f"[Linux剪贴板] 失败: {e}，请安装 xclip")
        return False


def copy_image_to_clipboard(image_bytes):
    """跨平台剪贴板入口"""
    system = platform.system()
    if system == "Windows":
        return copy_image_to_clipboard_windows(image_bytes)
    elif system == "Darwin":
        return copy_image_to_clipboard_mac(image_bytes)
    elif system == "Linux":
        return copy_image_to_clipboard_linux(image_bytes)
    return False


def process_images(images, suggestion_title, suggestion_options):
    """
    处理图片数组：解码 base64，保存并放入剪切板
    """
    processed_count = 0
    results = []
    
    if not images:
        print("[图片] 未接收到图片数据")
        return processed_count, results
    
    print(f"[图片] 接收到 {len(images)} 张图片")
    print(f"[图片] 建议标题: {suggestion_title[:100] if suggestion_title else '空'}")
    print(f"[图片] 建议选项: {suggestion_options[:200] if suggestion_options else '空'}")
    
    for i, img_data in enumerate(images):
        try:
            # 解码 base64
            if isinstance(img_data, str) and ',' in img_data:
                header, base64_string = img_data.split(',', 1)
                image_bytes = base64.b64decode(base64_string)
            elif isinstance(img_data, str):
                image_bytes = base64.b64decode(img_data)
            elif isinstance(img_data, dict) and 'base64' in img_data:
                image_bytes = base64.b64decode(img_data['base64'])
            else:
                # 可能直接是 bytes
                image_bytes = img_data
            
            print(f"[图片 {i+1}] 解码后大小: {len(image_bytes)} 字节")
            
            # 验证是否为有效图片
            try:
                test_img = Image.open(io.BytesIO(image_bytes))
                print(f"[图片 {i+1}] 有效图片: format={test_img.format}, mode={test_img.mode}, size={test_img.size}")
            except Exception as e:
                print(f"[图片 {i+1}] 无效图片: {e}")
                continue
            
            # 保存到本地（供用户验证原图是否正确）
            timestamp = int(time.time() * 1000)
            ext = 'png'
            if 'jpeg' in str(test_img.format).lower() or 'jpg' in str(test_img.format).lower():
                ext = 'jpg'
            filename = f"image_{timestamp}_{i}.{ext}"
            filepath = os.path.join(IMAGE_SAVE_DIR, filename)
            
            with open(filepath, 'wb') as f:
                f.write(image_bytes)
            print(f"[图片 {i+1}] 已保存到: {filepath}")
            
            # 复制到剪贴板
            success = copy_image_to_clipboard(image_bytes)
            if success:
                processed_count += 1
                results.append({
                    "index": i,
                    "filepath": filepath,
                    "clipboard": True
                })
                print(f"[图片 {i+1}] ✓ 已放入剪切板")
                pyautogui.hotkey('ctrl', 'v')
            else:
                results.append({
                    "index": i,
                    "filepath": filepath,
                    "clipboard": False
                })
                print(f"[图片 {i+1}] ✗ 剪切板失败，但文件已保存")
                
        except Exception as e:
            import traceback
            print(f"[图片 {i+1}] 处理失败: {e}")
            traceback.print_exc()
            continue
    
    return processed_count, results


def wait_and_click(image_path, timeout=10, confidence=0.8):
    """等待图片出现并点击，返回是否成功"""
    print("等待图片出现并点击")
    start_time = time.time()
    
    while time.time() - start_time < timeout:
        try:
            location = pyautogui.locateOnScreen(image_path, confidence=confidence)
            if location:
                time.sleep(1.5)  # 等待图片稳定
                location = pyautogui.locateOnScreen(image_path, confidence=confidence)
                center = pyautogui.center(location)
                pyautogui.click(center)
                return center
        except pyautogui.ImageNotFoundException:
            # print(f"Image not found")
            pyautogui.scroll(-30)
            pass

        time.sleep(0.5)  # 降低 CPU 占用
    
    return False  # 超时未找到

app = Flask(__name__)



@app.route("/wenti", methods=["POST"])
def wenti():
    data = request.get_json(silent=True) or request.form.to_dict()

    title = data.get("title", "")
    options = data.get("options", "")
    q_type = data.get("type", "")
    images = data.get('images', [])
    suggestion_title = data.get('suggestion_title', '')
    suggestion_options = data.get('suggestion_options', '')

    # 构建提示词
    if q_type == "completion":
        prompt = f"你是题库答题器。请回答以下题目，只给出最终答案，如有多个答案用；隔开，不要有类似于“答案是”、“答案：”这样的表述，不要多余解释。\n" \
                 f"题型: {q_type}\n" \
                 f"题目: {suggestion_title or title}"
    elif q_type == "judgement":
        prompt = f"你是题库答题器。请回答以下题目，仅输出“对”或“错”，不要输出前缀、提示语或解释。\n" \
                 f"题型: 判断题\n" \
                 f"题目: {suggestion_title or title}\n" \
                 f"选项：对；错"
    else:
        prompt = f"你是题库答题器。请回答以下题目，只给出最终答案选项的内容，不要有类似于“答案是”、“答案：”这样的表述，不要多余解释。\n" \
                 f"题型: {q_type}\n" \
                 f"题目: {suggestion_title or title}\n" \
                 f"选项: {suggestion_options or options}"

    try:
        center = wait_and_click('kaishi.png', timeout=60)
        pyautogui.click(center.x-745,center.y-40)
        if images:
            process_images(images, title, options)
        pyperclip.copy(prompt)
        pyautogui.hotkey('ctrl', 'v')
        time.sleep(0.5)
        pyautogui.press('enter')

        
        # pyautogui.moveTo(1300, 790)
        pyautogui.scroll(-30)  # 向上滚动
        try:
            location1 = pyautogui.locateOnScreen('kaishi.png', confidence=0.95)
        except pyautogui.ImageNotFoundException:
            location1 = None
        print(location1)
        while not location1:
            time.sleep(1)
            try:
                location1 = pyautogui.locateOnScreen('kaishi.png', confidence=0.95)
            except pyautogui.ImageNotFoundException:
                location1 = None
            print(location1)
        time.sleep(1.5)  # 等待图片稳定
        wait_and_click('button.png', timeout=160)
        answer = pyperclip.paste()
        # response = client.chat.completions.create(
        #     model='deepseek-ai/DeepSeek-V4-Pro-0813',
        #     messages=[{'role': 'user', 'content': prompt}],
        #     stream=False
        # )
        # answer = response.choices[0].message.content.strip()
    except Exception as e:
        print(f"AI请求失败: {str(e)}")
        answer = f""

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