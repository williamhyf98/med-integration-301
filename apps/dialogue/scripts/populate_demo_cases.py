"""
Populate the demo with comparison cases: G9-V-Med-0320 vs Lingshu-32B.
Each case creates 2 sessions (one per model), looking exactly like a normal
frontend chat: user question + images -> assistant raw answer.
"""
import base64, json, os, sqlite3, time
from PIL import Image
import io

os.environ.pop("http_proxy", None)
os.environ.pop("https_proxy", None)
os.environ.pop("all_proxy", None)

DB_FILE = "/local_data/huojianfan/med-integration-301/apps/dialogue/backend/chat_history.db"
RESULTS_FILE = "/local_data/huojianfan/med-integration-301/apps/dialogue/backend/medbench_judge_results.json"

SELECTED_INDICES = [150, 107, 233, 259, 42]

LABELS = [
    "影像报告OCR-实体识别",
    "CT鉴别诊断-胸腔积液",
    "序列影像-肺癌靶向疗效",
    "乳腺治疗方案-囊肿诊断",
    "病程评估-神经纤维瘤",
]

MODELS = ["G9-V-Med-0320", "Lingshu-32B"]

DELETE_PATTERNS = [
    "%[G9V vs Lingshu]%",
    "%[对比]%",
    "%[对比%]%",
    "%g9v-demo-%",
    "%lingshu-demo-%",
]


def img_to_data_url(path, max_size=800):
    img = Image.open(path)
    if img.mode in ("RGBA", "P", "LA"):
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[-1] if img.mode == "RGBA" else None)
        img = bg
    elif img.mode != "RGB":
        img = img.convert("RGB")
    if max(img.size) > max_size:
        ratio = max_size / max(img.size)
        img = img.resize((int(img.width * ratio), int(img.height * ratio)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    b64 = base64.b64encode(buf.getvalue()).decode()
    return f"data:image/jpeg;base64,{b64}"


def main():
    with open(RESULTS_FILE) as f:
        all_data = json.load(f)

    cases = [all_data[i] for i in SELECTED_INDICES]

    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()

    for pat in DELETE_PATTERNS:
        c.execute("SELECT id FROM sessions WHERE title LIKE ?", (pat,))
        for (sid,) in c.fetchall():
            c.execute("DELETE FROM messages WHERE session_id = ?", (sid,))
            c.execute("DELETE FROM sessions WHERE id = ?", (sid,))
            print(f"Deleted old session: {sid}")
    conn.commit()

    ts = int(time.time())

    for i, (case, label) in enumerate(zip(cases, LABELS)):
        question_text = case["question"].strip()

        images_b64 = []
        for ip in case.get("images", []):
            if os.path.isfile(ip):
                try:
                    images_b64.append(img_to_data_url(ip))
                except Exception as e:
                    print(f"  Warning: {ip}: {e}")
        images_json = json.dumps(images_b64)

        for model_name in MODELS:
            sid = f"{model_name.lower().replace('.','')}-demo-{i+1}-{ts}"
            title = question_text[:30].replace("\n", " ")

            answer = case.get(model_name, "")

            c.execute("INSERT INTO sessions (id, title) VALUES (?, ?)", (sid, title))

            c.execute(
                "INSERT INTO messages (session_id, role, content, images_json, model, use_system_prompt, enable_think) "
                "VALUES (?, 'user', ?, ?, ?, 0, 0)",
                (sid, question_text, images_json, model_name),
            )

            c.execute(
                "INSERT INTO messages (session_id, role, content, images_json, model, use_system_prompt, enable_think) "
                "VALUES (?, 'assistant', ?, '[]', ?, 0, 0)",
                (sid, answer, model_name),
            )

            conn.commit()
            n_imgs = len(images_b64)
            print(f"Created: [{model_name}] {label}  ({n_imgs} imgs, answer {len(answer)} chars)")

    conn.close()
    print(f"\nDone! Created {len(cases) * len(MODELS)} sessions ({len(cases)} cases x {len(MODELS)} models).")


if __name__ == "__main__":
    main()
