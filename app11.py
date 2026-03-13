import streamlit as st
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse
import time

# ── Page config ───────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="WebGuide AI",
    page_icon="🧭",
    layout="centered",
)

st.markdown("""
<style>
    .main-title   { font-size: 2.2rem; font-weight: 800; color: #1F3864; letter-spacing: -0.5px; }
    .brand-accent { color: #4A90D9; }
    .sub-title    { font-size: 1rem; color: #666; margin-bottom: 1.2rem; }
    .stat-box     { background: #1F3864; color: white; border-radius: 8px;
                    padding: 1rem; text-align: center; }
    .stat-num     { font-size: 2rem; font-weight: 700; }
    .stat-label   { font-size: 0.82rem; opacity: 0.85; }
    .page-card    { background: #f8f9fb; border-left: 4px solid #1F3864;
                    padding: 0.6rem 1rem; margin-bottom: 0.5rem;
                    border-radius: 4px; font-size: 0.9rem; }
    .step-badge   { background: #e8f0fe; color: #1F3864; font-weight: 600;
                    padding: 2px 10px; border-radius: 12px; font-size: 0.8rem; }
    .chat-source  { font-size: 0.78rem; color: #888; margin-top: 4px; }
    .api-tip      { background: #fff8e1; border-left: 4px solid #f9a825;
                    padding: 0.7rem 1rem; border-radius: 4px; font-size: 0.88rem; }
    .blocked-box  { background: #fff0f0; border: 2px solid #d32f2f;
                    border-radius: 10px; padding: 1.4rem 1.6rem; text-align: center; }
    .blocked-icon { font-size: 3rem; }
    .blocked-title{ color: #d32f2f; font-size: 1.3rem; font-weight: 700; margin: 0.4rem 0; }
    .blocked-msg  { color: #555; font-size: 0.92rem; }
    .warn-box     { background: #fff8e1; border: 2px solid #f9a825;
                    border-radius: 10px; padding: 1.4rem 1.6rem; text-align: center; }
    .warn-title   { color: #e65100; font-size: 1.3rem; font-weight: 700; margin: 0.4rem 0; }
    .safe-badge   { background: #e8f5e9; border-left: 4px solid #2e7d32;
                    padding: 0.5rem 1rem; border-radius: 4px; font-size: 0.88rem;
                    color: #2e7d32; font-weight: 600; }
    .cite-box     { background: #f4f6fb; border: 1px solid #dce3f0;
                    border-radius: 8px; padding: 0.8rem 1rem; margin-bottom: 0.5rem; }
    .cite-num     { display: inline-block; background: #1F3864; color: white;
                    font-size: 0.72rem; font-weight: 700; border-radius: 50%;
                    width: 20px; height: 20px; text-align: center; line-height: 20px;
                    margin-right: 6px; flex-shrink: 0; }
    .cite-url     { font-size: 0.8rem; font-weight: 600; color: #1F3864;
                    word-break: break-all; }
    .cite-snippet { font-size: 0.8rem; color: #555; margin-top: 4px;
                    line-height: 1.5; border-left: 3px solid #c5d3ea;
                    padding-left: 8px; margin-left: 26px; }
    .suggest-chip { display: inline-block; background: #e8f0fe; color: #1F3864;
                    border: 1px solid #b3c7f0; border-radius: 20px;
                    padding: 5px 14px; font-size: 0.85rem; margin: 4px 4px 4px 0;
                    cursor: pointer; font-weight: 500; }
</style>
""", unsafe_allow_html=True)

# ── Session state ─────────────────────────────────────────────────────────────
for key, default in {
    "crawled_pages": {},
    "base_url": "",
    "chunks": [],
    "index": None,
    "embedder": None,
    "kb_ready": False,
    "chat_history": [],
    "gemini_api_key": "",
    "safety_result": None,
    "suggested_questions": [],   # auto-generated starter questions
}.items():
    if key not in st.session_state:
        st.session_state[key] = default


# ══════════════════════════════════════════════════════════════════════════════
# SAFETY CHECK ENGINE
# ══════════════════════════════════════════════════════════════════════════════

# ── Blocked categories (auto-rejected, no override) ───────────────────────────
BLOCKED_KEYWORDS = [
    # Adult / explicit
    "porn","xxx","sex","nude","naked","adult","erotic","hentai","onlyfans",
    "cam4","xvideo","xhamster","pornhub","redtube","youporn","brazzers",
    "playboy","penthouse","nsfw","18plus","18+","milf","escorts","stripper",
    # Dark web / illegal
    "darkweb","dark-web","onion","tor2web","silkroad","drug","cocaine",
    "heroin","weapon","hitman","illegal","hack","carding","phishing",
    "malware","ransomware","exploit","deepweb",
    # Betting / gambling
    "casino","poker","gambling","betting","bookie","sportsbetting","bet365",
    "draftkings","fanduel","1xbet","bovada","betway","slots","roulette",
    "blackjack","wager","lottery","sweepstakes",
    # Violence / extremism
    "gore","violence","torture","terrorist","extremist","jihad","suicide",
    "selfharm","self-harm",
]

# ── Suspicious TLDs often used for shady sites ────────────────────────────────
SUSPICIOUS_TLDS = [".onion", ".to", ".ws", ".cc", ".pw", ".top", ".xyz",
                   ".click", ".loan", ".win", ".bid", ".stream"]

# ── Warning keywords (allowed but user sees a caution notice) ─────────────────
WARNING_KEYWORDS = [
    "vape","tobacco","cigarette","alcohol","wine","beer","whiskey","vodka",
    "dispensary","weed","cannabis","cbd","crypto","nft","forex","trading",
    "payday","loan","debt","diet","weight-loss","supplement","steroid",
]


def check_url_safety(url: str) -> dict:
    """
    Returns a dict:
        status  : "safe" | "warning" | "blocked"
        category: short label, e.g. "Adult Content"
        reason  : human-readable explanation
        icon    : emoji
    """
    parsed   = urlparse(url.lower())
    full_url = url.lower()
    domain   = parsed.netloc.replace("www.", "")
    path     = parsed.path

    # 1️⃣ Dark-web .onion check
    if domain.endswith(".onion") or ".onion" in full_url:
        return {"status": "blocked", "category": "Dark Web",
                "reason": "This appears to be a Tor / dark-web address (.onion). Access is blocked.",
                "icon": "🕵️"}

    # 2️⃣ Suspicious TLD
    for tld in SUSPICIOUS_TLDS:
        if domain.endswith(tld):
            return {"status": "warning", "category": "Suspicious Domain",
                    "reason": f"This domain uses the '{tld}' TLD which is commonly associated with low-trust or spam sites.",
                    "icon": "⚠️"}

    # 3️⃣ Blocked keyword scan (domain + path)
    scan_target = domain + path
    for kw in BLOCKED_KEYWORDS:
        if kw in scan_target:
            # Map keyword to a friendly category name
            if any(k in kw for k in ["porn","xxx","sex","nude","naked","adult",
                                      "erotic","hentai","onlyfans","cam","xvideo",
                                      "xhamster","pornhub","redtube","youporn",
                                      "brazzers","playboy","penthouse","nsfw",
                                      "18plus","18+","milf","escorts","stripper"]):
                cat = "Adult / 18+ Content"
                icon = "🔞"
            elif any(k in kw for k in ["casino","poker","gambling","betting",
                                        "bookie","bet365","draftkings","fanduel",
                                        "1xbet","bovada","betway","slots","roulette",
                                        "blackjack","wager","lottery","sweepstakes"]):
                cat = "Gambling / Betting"
                icon = "🎰"
            elif any(k in kw for k in ["darkweb","dark-web","onion","tor2web",
                                        "silkroad","drug","cocaine","heroin",
                                        "weapon","hitman","illegal","deepweb"]):
                cat = "Illegal / Dark Web Content"
                icon = "⛔"
            elif any(k in kw for k in ["hack","carding","phishing","malware",
                                        "ransomware","exploit"]):
                cat = "Malicious / Hacking Site"
                icon = "☠️"
            elif any(k in kw for k in ["gore","violence","torture","terrorist",
                                        "extremist","jihad","suicide","selfharm"]):
                cat = "Violent / Extremist Content"
                icon = "🚫"
            else:
                cat = "Restricted Content"
                icon = "⛔"
            return {"status": "blocked", "category": cat, "icon": icon,
                    "reason": f"The URL contains content associated with '{kw}', which falls under the '{cat}' category."}

    # 4️⃣ Warning keyword scan
    for kw in WARNING_KEYWORDS:
        if kw in scan_target:
            return {"status": "warning", "category": "Sensitive Content",
                    "icon": "⚠️",
                    "reason": f"This site may contain content related to '{kw}'. Please proceed only if appropriate for your audience."}

    # 5️⃣ All clear
    return {"status": "safe", "category": "Safe", "icon": "✅",
            "reason": "No harmful content detected in the URL."}


# ══════════════════════════════════════════════════════════════════════════════
# FEATURE 1 — CRAWLING
# ══════════════════════════════════════════════════════════════════════════════

def is_same_domain(url, base):
    return urlparse(url).netloc == urlparse(base).netloc

def extract_text(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header", "noscript"]):
        tag.decompose()
    return " ".join(soup.get_text(separator=" ").split())

def get_links(html, base_url):
    soup  = BeautifulSoup(html, "html.parser")
    links = set()
    for a in soup.find_all("a", href=True):
        href = urljoin(base_url, a["href"]).split("#")[0]
        if is_same_domain(href, base_url) and href.startswith("http"):
            links.add(href)
    return list(links)

def crawl_website(start_url, max_pages=20):
    visited = {}
    queue   = [start_url]
    seen    = {start_url}
    headers = {"User-Agent": "Mozilla/5.0 (compatible; WebGuideAI/1.0)"}
    bar     = st.progress(0, text="Starting crawl…")
    status  = st.empty()
    while queue and len(visited) < max_pages:
        url = queue.pop(0)
        status.markdown(f"🌐 Crawling: `{url[:80]}`")
        bar.progress(len(visited) / max_pages,
                     text=f"Crawled {len(visited)} / {max_pages} pages…")
        try:
            resp = requests.get(url, timeout=8, headers=headers)
            if resp.status_code != 200:
                continue
            if "text/html" not in resp.headers.get("Content-Type", ""):
                continue
            text  = extract_text(resp.text)
            links = get_links(resp.text, start_url)
            if len(text) > 50:
                visited[url] = text
            for link in links:
                if link not in seen:
                    seen.add(link)
                    queue.append(link)
        except Exception:
            pass
    bar.progress(1.0, text="✅ Crawl complete!")
    status.empty()
    return visited


# ══════════════════════════════════════════════════════════════════════════════
# FEATURE 2 — KNOWLEDGE BASE
# ══════════════════════════════════════════════════════════════════════════════

def split_into_chunks(text, url, chunk_size=400, overlap=80):
    words  = text.split()
    chunks = []
    start  = 0
    while start < len(words):
        end   = min(start + chunk_size, len(words))
        chunks.append({"text": " ".join(words[start:end]), "url": url})
        if end == len(words):
            break
        start += chunk_size - overlap
    return chunks

@st.cache_resource(show_spinner=False)
def load_embedder():
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer("all-MiniLM-L6-v2")

def build_knowledge_base(pages):
    import faiss, numpy as np

    msg = st.empty()

    # Step 1 — Chunking
    msg.info("📝 Step 1 / 3 — Splitting pages into text chunks…")
    all_chunks = []
    for url, text in pages.items():
        all_chunks.extend(split_into_chunks(text, url))
    msg.success(f"✅ Step 1 done — {len(all_chunks)} chunks from {len(pages)} pages.")
    time.sleep(0.4)

    # Step 2 — Embeddings
    msg.info("🧠 Step 2 / 3 — Generating embeddings…")
    embedder = load_embedder()
    texts    = [c["text"] for c in all_chunks]
    bar      = st.progress(0)
    BATCH    = 64
    all_vecs = []
    for i in range(0, len(texts), BATCH):
        batch = texts[i : i + BATCH]
        all_vecs.append(embedder.encode(batch, show_progress_bar=False))
        bar.progress(min((i + BATCH) / len(texts), 1.0),
                     text=f"Embedded {min(i+BATCH, len(texts))} / {len(texts)} chunks…")
    bar.empty()
    matrix = np.vstack(all_vecs).astype("float32")
    msg.success(f"✅ Step 2 done — {len(texts)} embeddings (dim={matrix.shape[1]}).")
    time.sleep(0.4)

    # Step 3 — FAISS
    msg.info("🗃️ Step 3 / 3 — Building FAISS index…")
    index = faiss.IndexFlatL2(matrix.shape[1])
    index.add(matrix)
    msg.success(f"✅ Knowledge base ready — {index.ntotal} vectors indexed!")

    return all_chunks, index, embedder


# ══════════════════════════════════════════════════════════════════════════════
# FEATURE 3 — GEMINI Q&A
# ══════════════════════════════════════════════════════════════════════════════

def retrieve_chunks(question, chunks, index, embedder, top_k=4):
    import numpy as np
    q_vec = embedder.encode([question], show_progress_bar=False).astype("float32")
    _, indices = index.search(q_vec, top_k)
    return [chunks[i] for i in indices[0] if i < len(chunks)]


def ask_gemini(question, context_chunks, api_key):
    """
    Call Gemini 2.0 Flash-Lite via the stable v1 API.
    Model  : gemini-2.5-flash  (free tier — 10 req/min · 250 req/day)
    API    : v1beta (required for Gemini 2.5)
    Retries: up to 3x with 15-second countdown on 429.
    Prompts Gemini to embed [1][2] citation markers tied to source chunks.
    """
    # Build numbered context so Gemini can reference [1], [2], etc.
    numbered_context = ""
    for i, c in enumerate(context_chunks, 1):
        numbered_context += f"[{i}] Source: {c['url']}\n{c['text']}\n\n"

    prompt = (
        "You are WebGuide AI, a helpful assistant that answers questions "
        "strictly based on the numbered website content snippets provided below.\n\n"
        "Rules:\n"
        "- Answer ONLY from the provided content. Do not use outside knowledge.\n"
        "- After each fact or sentence you use, add a citation like [1] or [2] "
        "  referring to the snippet number it came from.\n"
        "- Be concise and friendly.\n"
        "- If the answer is not in the content, say so clearly.\n\n"
        f"Content snippets:\n{numbered_context}\n"
        f"Question: {question}\n\n"
        "Answer (with [n] citations):"
    )

    # ── v1beta endpoint required for Gemini 2.5-flash ──────────────────
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={api_key}"
    )

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 512},
    }

    MAX_RETRIES  = 3
    WAIT_SECONDS = 20   # 20s buffer for 10 req/min window to reset

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = requests.post(url, json=payload, timeout=30)

            if resp.status_code == 200:
                return resp.json()["candidates"][0]["content"]["parts"][0]["text"]

            elif resp.status_code == 429:
                if attempt < MAX_RETRIES:
                    notice = st.empty()
                    for remaining in range(WAIT_SECONDS, 0, -1):
                        notice.warning(
                            f"⏳ Rate limit — auto-retrying in **{remaining}s** "
                            f"(attempt {attempt} of {MAX_RETRIES})…"
                        )
                        time.sleep(1)
                    notice.empty()
                    continue
                else:
                    return (
                        "⚠️ Still rate-limited after 3 attempts. "
                        "Please wait ~1 minute and ask again.\n\n"
                        "_Free tier: 10 req/min · 250 req/day_"
                    )

            elif resp.status_code == 403:
                return "⚠️ Invalid API key. Please check your Gemini API key in the sidebar."

            elif resp.status_code == 400:
                err = resp.json().get("error", {}).get("message", "Bad request")
                return f"⚠️ Gemini error: {err}"

            else:
                return f"⚠️ API error {resp.status_code}: {resp.text[:200]}"

        except Exception as e:
            return f"⚠️ Request failed: {e}"

    return "⚠️ Could not get a response after retries. Please try again shortly."


def render_citations(context_chunks):
    """
    Collapsible References panel with numbered citation cards.
    Each card: number badge · source URL · text snippet preview.
    """
    if not context_chunks:
        return
    with st.expander(f"📚 References  ({len(context_chunks)} sources used)", expanded=False):
        for i, chunk in enumerate(context_chunks, 1):
            snippet = chunk["text"][:220].strip()
            if len(chunk["text"]) > 220:
                snippet += "…"
            st.markdown(
                f'<div class="cite-box">'
                f'<div><span class="cite-num">{i}</span>'
                f'<a class="cite-url" href="{chunk["url"]}" target="_blank">{chunk["url"]}</a></div>'
                f'<div class="cite-snippet">{snippet}</div>'
                f'</div>',
                unsafe_allow_html=True,
            )


def offline_answer(context_chunks):
    """Shown when no API key is set — displays the best matching chunk."""
    best = context_chunks[0]["text"] if context_chunks else "No relevant content found."
    return (
        f"**Best matching content found:**\n\n{best[:500]}…\n\n"
        "_💡 Add your free Gemini API key in the sidebar to get proper AI-generated answers._"
    )


# ══════════════════════════════════════════════════════════════════════════════
# FEATURE 5 — SUGGESTED QUESTIONS
# ══════════════════════════════════════════════════════════════════════════════

def generate_suggested_questions(chunks, api_key):
    """
    Use Gemini to generate 5 natural starter questions from the indexed content.
    Falls back to keyword-based questions if no API key is provided.
    """
    # Pick a diverse sample of chunks (up to 6) spread across different pages
    seen_urls = set()
    sample    = []
    for chunk in chunks:
        if chunk["url"] not in seen_urls:
            sample.append(chunk)
            seen_urls.add(chunk["url"])
        if len(sample) >= 6:
            break

    sample_text = "\n\n".join(f"[{c['url']}]\n{c['text'][:300]}" for c in sample)

    # ── With Gemini API ───────────────────────────────────────────────────────
    if api_key:
        prompt = (
            "You are helping a user explore a website. "
            "Based on the content snippets below, generate exactly 5 short, "
            "natural questions a user might want to ask about this website.\n\n"
            "Rules:\n"
            "- Each question must be on its own line, numbered 1–5.\n"
            "- Questions should be diverse — cover different topics from the content.\n"
            "- Keep each question under 12 words.\n"
            "- Do NOT add any explanation, just the 5 numbered questions.\n\n"
            f"Content snippets:\n{sample_text}\n\n"
            "5 suggested questions:"
        )

        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"gemini-2.5-flash:generateContent?key={api_key}"
        )
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.7, "maxOutputTokens": 200},
        }
        try:
            resp = requests.post(url, json=payload, timeout=20)
            if resp.status_code == 200:
                raw   = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                lines = [
                    l.strip().lstrip("12345.-) ").strip()
                    for l in raw.strip().splitlines()
                    if l.strip() and l.strip()[0].isdigit()
                ]
                if lines:
                    return lines[:5]
        except Exception:
            pass

    # ── Offline fallback (no API key or API failed) ───────────────────────────
    fallback = [
        "What is this website about?",
        "What are the main topics covered here?",
        "What services or products are mentioned?",
        "Who is the target audience of this website?",
        "What key information can I find here?",
    ]
    return fallback


# ══════════════════════════════════════════════════════════════════════════════
# UI — SIDEBAR
# ══════════════════════════════════════════════════════════════════════════════

with st.sidebar:
    st.markdown("## 🧭 WebGuide AI")
    st.caption("AI-powered website knowledge chatbot")
    st.divider()

    # ── Gemini API key ────────────────────────────────────────────────────────
    st.markdown("### 🔑 Gemini API Key")
    st.markdown(
        '<div class="api-tip">'
        '🆓 <b>Free tier available!</b><br>'
        'Get your key at <a href="https://aistudio.google.com/app/apikey" target="_blank">'
        'aistudio.google.com</a><br>'
        '<small>10 requests/min · 250 req/day · No credit card needed</small>'
        '</div>',
        unsafe_allow_html=True,
    )
    st.write("")

    api_input = st.text_input(
        "Paste your API key",
        type="password",
        placeholder="AIza…",
        value=st.session_state.gemini_api_key,
    )
    if api_input != st.session_state.gemini_api_key:
        st.session_state.gemini_api_key = api_input

    if st.session_state.gemini_api_key:
        st.success("✅ Gemini API key saved  —  using **gemini-2.5-flash**")
    else:
        st.info("No key yet — raw content preview mode.")

    st.divider()
    st.markdown("### 📖 How it works")
    st.markdown("""
1. Enter a website URL  
2. Crawl & build knowledge base  
3. Ask any question!
""")

    if st.session_state.kb_ready:
        st.divider()
        st.markdown("### 📊 Session Stats")
        st.metric("Pages crawled",   len(st.session_state.crawled_pages))
        st.metric("Chunks indexed",  len(st.session_state.chunks))
        st.metric("Questions asked", len([m for m in st.session_state.chat_history
                                          if m["role"] == "user"]))

    if st.session_state.chat_history:
        st.divider()
        if st.button("🗑️ Clear Chat", use_container_width=True):
            st.session_state.chat_history = []
            st.rerun()


# ══════════════════════════════════════════════════════════════════════════════
# UI — MAIN
# ══════════════════════════════════════════════════════════════════════════════

st.markdown(
    '<div class="main-title">🧭 Web<span class="brand-accent">Guide</span> AI</div>',
    unsafe_allow_html=True,
)
st.markdown(
    '<div class="sub-title">Ask anything about any website — powered by Google Gemini.</div>',
    unsafe_allow_html=True,
)
st.divider()

# ── STEP 1: Crawl ─────────────────────────────────────────────────────────────
st.markdown('**<span class="step-badge">Step 1</span> &nbsp; Crawl a Website**',
            unsafe_allow_html=True)
st.write("")

with st.form("url_form"):
    url_input = st.text_input("Website URL", placeholder="https://example.com")
    max_pages = st.slider("Max pages to crawl", 5, 50, 15, 5)
    submitted = st.form_submit_button("🚀 Start Crawling", use_container_width=True)

if submitted:
    url = url_input.strip()
    if not url:
        st.error("Please enter a URL.")
    elif not url.startswith("http"):
        st.error("URL must start with http:// or https://")
    else:
        # ── Run safety check FIRST ────────────────────────────────────────────
        safety = check_url_safety(url)
        st.session_state.safety_result = safety

        if safety["status"] == "blocked":
            st.markdown(
                f'<div class="blocked-box">'
                f'<div class="blocked-icon">{safety["icon"]}</div>'
                f'<div class="blocked-title">🚫 Access Blocked — {safety["category"]}</div>'
                f'<div class="blocked-msg">{safety["reason"]}</div>'
                f'<br><small style="color:#aaa">WebGuide AI does not crawl restricted or harmful websites.</small>'
                f'</div>',
                unsafe_allow_html=True,
            )
        elif safety["status"] == "warning":
            st.markdown(
                f'<div class="warn-box">'
                f'<div class="blocked-icon">{safety["icon"]}</div>'
                f'<div class="warn-title">⚠️ Caution — {safety["category"]}</div>'
                f'<div class="blocked-msg">{safety["reason"]}</div>'
                f'</div>',
                unsafe_allow_html=True,
            )
            st.write("")
            if st.button("I understand — proceed with crawling anyway", type="secondary"):
                st.session_state.update({
                    "crawled_pages": {}, "base_url": url,
                    "chunks": [], "index": None, "kb_ready": False, "chat_history": [],
                })
                pages = crawl_website(url, max_pages=max_pages)
                st.session_state.crawled_pages = pages
                st.success(f"✅ Done! Crawled **{len(pages)}** pages.")
        else:
            # Safe — show green badge then crawl
            st.markdown(
                f'<div class="safe-badge">✅ Safety check passed — {safety["reason"]}</div>',
                unsafe_allow_html=True,
            )
            st.write("")
            st.session_state.update({
                "crawled_pages": {}, "base_url": url,
                "chunks": [], "index": None, "kb_ready": False, "chat_history": [],
            })
            pages = crawl_website(url, max_pages=max_pages)
            st.session_state.crawled_pages = pages
            st.success(f"✅ Done! Crawled **{len(pages)}** pages.")

# ── Crawl summary ─────────────────────────────────────────────────────────────
if st.session_state.crawled_pages:
    pages       = st.session_state.crawled_pages
    total_words = sum(len(t.split()) for t in pages.values())

    st.divider()
    st.subheader("📊 Crawl Summary")
    c1, c2, c3 = st.columns(3)
    for col, num, label in [
        (c1, len(pages),                       "Pages Crawled"),
        (c2, f"{total_words:,}",               "Words Extracted"),
        (c3, f"{total_words // len(pages):,}", "Avg Words / Page"),
    ]:
        col.markdown(
            f'<div class="stat-box"><div class="stat-num">{num}</div>'
            f'<div class="stat-label">{label}</div></div>',
            unsafe_allow_html=True,
        )

    with st.expander(f"📄 View all {len(pages)} crawled pages"):
        for i, (url, text) in enumerate(pages.items(), 1):
            st.markdown(
                f'<div class="page-card"><b>#{i}</b> <a href="{url}" target="_blank">{url}</a>'
                f' — <span style="color:#888">{len(text.split()):,} words</span></div>',
                unsafe_allow_html=True,
            )

    # ── STEP 2: Build KB ──────────────────────────────────────────────────────
    st.divider()
    st.markdown('**<span class="step-badge">Step 2</span> &nbsp; Build Knowledge Base**',
                unsafe_allow_html=True)
    st.write("")

    if not st.session_state.kb_ready:
        st.info("Chunk, embed, and index the crawled pages so you can query them.")
        if st.button("🧠 Build Knowledge Base", use_container_width=True):
            chunks, index, embedder = build_knowledge_base(pages)
            # Generate suggested questions right after KB is built
            with st.spinner("💡 Generating suggested questions…"):
                questions = generate_suggested_questions(
                    chunks, st.session_state.gemini_api_key
                )
            st.session_state.update({
                "chunks": chunks, "index": index,
                "embedder": embedder, "kb_ready": True,
                "suggested_questions": questions,
            })
            st.rerun()
    else:
        chunks = st.session_state.chunks
        unique = len({c["url"] for c in chunks})
        st.success(f"✅ Knowledge base ready — {len(chunks)} chunks from {unique} pages.")

    # ── STEP 3: Chat ──────────────────────────────────────────────────────────
    if st.session_state.kb_ready:
        st.divider()
        st.markdown('**<span class="step-badge">Step 3</span> &nbsp; Ask Questions**',
                    unsafe_allow_html=True)
        st.write("")

        # ── Suggested questions ───────────────────────────────────────────────
        if st.session_state.suggested_questions:
            st.markdown("**💡 Suggested questions — click any to ask:**")
            cols = st.columns(1)
            for i, q in enumerate(st.session_state.suggested_questions):
                if st.button(f"💬  {q}", key=f"sq_{i}", use_container_width=True):
                    # Inject the suggested question as if the user typed it
                    st.session_state["_inject_question"] = q
                    st.rerun()
            st.write("")

        if not st.session_state.gemini_api_key:
            st.warning(
                "💡 No Gemini API key set — showing raw matched content. "
                "Get a **free** key at [aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey) "
                "and paste it in the sidebar."
            )

        # Render chat history
        for msg in st.session_state.chat_history:
            with st.chat_message(msg["role"],
                                 avatar="🧭" if msg["role"] == "assistant" else "🙋"):
                st.markdown(msg["content"])
                if msg["role"] == "assistant" and msg.get("context_chunks"):
                    render_citations(msg["context_chunks"])

        # ── Handle suggested question click ───────────────────────────────────
        injected = st.session_state.pop("_inject_question", None)

        # Chat input — also fires when a suggestion chip was clicked
        typed = st.chat_input("Ask a question about the website…")
        question = injected or typed

        if question:
            st.session_state.chat_history.append(
                {"role": "user", "content": question, "context_chunks": []}
            )
            with st.chat_message("user", avatar="🙋"):
                st.markdown(question)

            with st.chat_message("assistant", avatar="🧭"):
                with st.spinner("Searching knowledge base…"):
                    relevant = retrieve_chunks(
                        question,
                        st.session_state.chunks,
                        st.session_state.index,
                        st.session_state.embedder,
                        top_k=4,
                    )
                    api_key = st.session_state.gemini_api_key
                    answer  = ask_gemini(question, relevant, api_key) if api_key \
                              else offline_answer(relevant)

                st.markdown(answer)
                render_citations(relevant)

            st.session_state.chat_history.append(
                {"role": "assistant", "content": answer, "context_chunks": relevant}
            )
