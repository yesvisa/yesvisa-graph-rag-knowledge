"""Opt-in zh-TW voice input/output for the existing multi-turn YesVisa gateway.

No alternative answer store, new service IDs, or server-side audio recording.
Browser speech recognition may use the browser provider's speech service.
Text fallback is always available. This is a release candidate, not a live claim.
"""
from __future__ import annotations

import re

import gradio as gr

LISTEN_JS = r"""(current) => new Promise((resolve) => {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) { resolve([current || '', '這個瀏覽器不支援語音辨識，請直接輸入文字。']); return; }
    if (!window.isSecureContext) { resolve([current || '', '請使用 HTTPS 網頁或文字輸入。']); return; }
    const recognizer = new SR();
    recognizer.lang = 'zh-TW';
    recognizer.continuous = false;
    recognizer.interimResults = false;
    let finished = false;
    let timer;
    const done = (text, status) => {
        if (finished) return;
        finished = true;
        clearTimeout(timer);
        resolve([text, status]);
    };
    recognizer.onresult = (event) => {
        const transcript = Array.from(event.results).map(r => r[0].transcript).join('').trim();
        done(transcript || current || '', transcript ? '辨識完成，請核對文字再送出。' : '沒有辨識到內容，請改用文字。');
    };
    recognizer.onerror = () => done(current || '', '麥克風未授權或辨識失敗，請改用文字。');
    recognizer.onend = () => done(current || '', '辨識結束，請輸入問題或重新錄音。');
    timer = setTimeout(() => { done(current || '', '辨識逾時，請改用文字。'); try { recognizer.abort(); } catch (_) {} }, 25000);
    try { recognizer.start(); } catch (_) { done(current || '', '無法啟動語音辨識，請改用文字。'); }
})"""

SPEAK_JS = r"""(answer) => {
    if (!window.speechSynthesis || !window.SpeechSynthesisUtterance) return ['這個瀏覽器不支援朗讀，請看文字回答。'];
    if (!(answer || '').trim()) return ['請先取得回答。'];
    window.speechSynthesis.cancel();
    const speech = new SpeechSynthesisUtterance(answer);
    speech.lang = 'zh-TW';
    const voice = window.speechSynthesis.getVoices().find(v => v.lang.toLowerCase() === 'zh-tw');
    if (voice) speech.voice = voice;
    window.speechSynthesis.speak(speech);
    return ['開始朗讀；可隨時停止。'];
}"""

STOP_JS = "() => { if (window.speechSynthesis) window.speechSynthesis.cancel(); return ['已停止朗讀。']; }"


def spoken_text(answer: str) -> str:
    # Preserve the answer's conditions, while avoiding reading markup/URLs aloud.
    answer = re.sub(r"\[([^\]]+)\]\(https?://[^\s)]+\)", r"\1", answer)
    answer = re.sub(r"https?://[^\s<>]+", "", answer)
    return re.sub(r"[*_`#]", "", answer).strip()


def make_handlers(query_turn):
    def submit(message, context, history):
        message = (message or "").strip()
        history = list(history or [])
        if not message:
            return history, context or "", "", "", "請先輸入問題。"
        if message in {"重新開始", "清除對話", "重來"}:
            return [], "", "", "", "已清除本次對話。"
        if len(message) > 2000:
            return history, context or "", message, "", "請將問題縮短至2000字內。"
        try:
            result = query_turn(message, context or "")
            answer, next_context = result["answer"], result["next_context_json"]
            if not isinstance(answer, str) or not answer.strip() or not isinstance(next_context, str):
                raise ValueError("invalid gateway response")
        except Exception:
            # Retain previous context; never invent availability or a completion date.
            return history, context or "", message, "", "暫時無法查詢，請再試或聯繫新中旅快簽官方LINE。"
        history = (history + [{"role": "user", "content": message}, {"role": "assistant", "content": answer}])[-20:]
        return history, next_context, "", spoken_text(answer), "已取得回答。"

    def reset():
        return [], "", "", "", "已清除本次對話。"

    return submit, reset


def add_voice_tab(query_turn):
    submit, reset = make_handlers(query_turn)
    with gr.Tab("語音AI問答"):
        gr.Markdown("### 用平常說話的方式問台胞證\n先說需求，再依回覆補充所在區域、交通、到店時間或取件期限。請勿說出護照號碼、身分證號或完整住址。語音辨識由瀏覽器提供，可能使用其語音服務；本頁只把核對後的文字送至既有問答引擎。")
        context = gr.State(value="", time_to_live=1800)
        history = gr.Chatbot(label="語音AI對話", height=420)
        message = gr.Textbox(label="語音辨識文字或直接輸入", placeholder="例如：台胞證要帶什麼？哪一家最快？")
        last_reply = gr.Textbox(label="待朗讀回答", visible=False)
        status = gr.Textbox(label="狀態", interactive=False)
        with gr.Row():
            listen = gr.Button("開始語音辨識")
            send = gr.Button("確認文字並送出", variant="primary")
        with gr.Row():
            speak = gr.Button("朗讀最新回答")
            stop = gr.Button("停止朗讀")
            clear = gr.Button("重新開始")
        listen.click(fn=None, inputs=[message], outputs=[message, status], js=LISTEN_JS, queue=False, api_visibility="private")
        for event in (send.click, message.submit):
            event(submit, [message, context, history], [history, context, message, last_reply, status], api_visibility="private", concurrency_limit=1, concurrency_id="voice_dialog")
        speak.click(fn=None, inputs=[last_reply], outputs=[status], js=SPEAK_JS, queue=False, api_visibility="private")
        stop.click(fn=None, inputs=[], outputs=[status], js=STOP_JS, queue=False, api_visibility="private")
        clear.click(reset, [], [history, context, message, last_reply, status], api_visibility="private").then(fn=None, inputs=[], outputs=[status], js="() => { if (window.speechSynthesis) window.speechSynthesis.cancel(); return ['已清除本次對話。']; }", queue=False, api_visibility="private")
        gr.Markdown("語音問答使用同一個既有多輪文字查詢引擎。急件、特殊營業日及個案取件仍須門市確認。")
