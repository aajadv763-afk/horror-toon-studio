import os

files = {
    "backend/requirements.txt": """fastapi
uvicorn
python-multipart
edge-tts
moviepy==1.0.3
pillow
numpy
google-genai
""",

    "backend/services/__init__.py": "",

    "backend/services/tts_service.py": """import subprocess

VOICES = {
    "narrator_hi": ("hi-IN-MadhurNeural", "-15Hz", "-10%"),
    "ghost_hi": ("hi-IN-SwaraNeural", "-25Hz", "-15%"),
    "monster_en": ("en-US-ChristopherNeural", "-35Hz", "-20%"),
    "human_hi": ("hi-IN-MadhurNeural", "+0Hz", "+0%"),
}

def generate_voice(text: str, voice_id: str, output_path: str) -> str:
    voice, pitch, rate = VOICES.get(voice_id, VOICES["narrator_hi"])
    cmd = [
        "edge-tts",
        "--voice", voice,
        f"--pitch={pitch}",
        f"--rate={rate}",
        "--text", text,
        "--write-media", output_path,
    ]
    subprocess.run(cmd, check=True)
    return output_path
""",

    "backend/services/story_service.py": """import os
import json
from google import genai

def generate_horror_scenes(prompt: str):
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return [
            {
                "dialogue": f"Raat ke andhere mein {prompt} shuru hua...",
                "voice": "narrator_hi",
                "motion": "walk",
            },
            {
                "dialogue": "Achanak peeche se ek thandi aawaz aayi — ruk jao!",
                "voice": "ghost_hi",
                "motion": "float",
            },
        ]

    client = genai.Client(api_key=api_key)
    sys_prompt = (
        "Return a JSON array of 4 horror animation scenes in Hinglish. "
        "Each item must have keys: 'dialogue' (string), 'voice' ('narrator_hi' or 'ghost_hi'), "
        "'motion' ('walk', 'float', 'jumpscare'). Topic: " + prompt
    )
    resp = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=sys_prompt,
        config={"response_mime_type": "application/json"},
    )
    return json.loads(resp.text)
""",

    "backend/services/render_service.py": """import os
import numpy as np
from PIL import Image
if not hasattr(Image, "ANTIALIAS"):
    Image.ANTIALIAS = Image.Resampling.LANCZOS

from moviepy.editor import (
    ImageClip, ColorClip, AudioFileClip, CompositeVideoClip, concatenate_videoclips
)

def render_project_mp4(scenes: list, output_path: str, aspect: str = "16:9"):
    W, H = (1280, 720) if aspect == "16:9" else (720, 1280)
    final_clips = []

    for sc in scenes:
        audio_path = sc.get("audioPath")
        if audio_path and os.path.exists(audio_path):
            audio_clip = AudioFileClip(audio_path)
            dur = max(2.0, audio_clip.duration + 0.3)
        else:
            audio_clip = None
            dur = float(sc.get("duration", 3.5))

        bg_path = sc.get("backgroundPath")
        if bg_path and os.path.exists(bg_path):
            bg_clip = ImageClip(bg_path).resize((W, H)).set_duration(dur)
        else:
            bg_clip = ColorClip(size=(W, H), color=(15, 15, 24)).set_duration(dur)

        layers = [bg_clip]

        for ch in sc.get("characters", []):
            ch_path = ch.get("imagePath")
            if not ch_path or not os.path.exists(ch_path):
                continue

            start_x = ch.get("startX", 100)
            start_y = ch.get("startY", 250)
            end_x = ch.get("endX", 700)
            end_y = ch.get("endY", 250)
            scale_h = max(60, int(ch.get("height", 240) * 1.6))
            motion = ch.get("motion", "walk")

            c_clip = ImageClip(ch_path).resize(height=scale_h).set_duration(dur)

            def make_pos(sx, sy, ex, ey, d, m):
                def pos(t):
                    p = min(1.0, t / d)
                    x = sx + (ex - sx) * p
                    y = sy + (ey - sy) * p
                    if m == "walk":
                        y += 12 * np.sin(10 * t)
                    elif m == "float":
                        y += 28 * np.sin(3 * t)
                    return (int(x), int(y))
                return pos

            c_clip = c_clip.set_position(make_pos(start_x, start_y, end_x, end_y, dur, motion))
            layers.append(c_clip)

        comp = CompositeVideoClip(layers, size=(W, H)).set_duration(dur)
        if audio_clip:
            comp = comp.set_audio(audio_clip)
        final_clips.append(comp)

    movie = concatenate_videoclips(final_clips, method="compose")
    movie.write_videofile(output_path, fps=24, codec="libx264", audio_codec="aac")
    return output_path
""",

    "backend/main.py": """import os
import uuid
import shutil
from fastapi import FastAPI, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from services.tts_service import generate_voice
from services.story_service import generate_horror_scenes
from services.render_service import render_project_mp4

os.makedirs("uploads", exist_ok=True)
os.makedirs("outputs", exist_ok=True)

app = FastAPI(title="Horror Toon Studio API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/uploads", StaticFiles(directory="uploads"), name="uploads")
app.mount("/outputs", StaticFiles(directory="outputs"), name="outputs")

class StoryReq(BaseModel):
    prompt: str

class RenderReq(BaseModel):
    aspect: str = "16:9"
    scenes: list

@app.post("/api/upload")
async def upload_asset(file: UploadFile = File(...)):
    ext = os.path.splitext(file.filename)[1] or ".png"
    fname = f"{uuid.uuid4().hex}{ext}"
    path = os.path.join("uploads", fname)
    with open(path, "wb") as f:
        shutil.copyfileobj(file.file, f)
    return {"url": f"/uploads/{fname}", "path": path}

@app.post("/api/story")
async def create_story(req: StoryReq):
    return {"scenes": generate_horror_scenes(req.prompt)}

@app.post("/api/tts")
async def create_tts(text: str = Form(...), voice_id: str = Form("narrator_hi")):
    fname = f"tts_{uuid.uuid4().hex}.mp3"
    out_path = os.path.join("uploads", fname)
    generate_voice(text, voice_id, out_path)
    return {"url": f"/uploads/{fname}", "path": out_path}

@app.post("/api/render")
async def render_video(req: RenderReq):
    fname = f"movie_{uuid.uuid4().hex}.mp4"
    out_path = os.path.join("outputs", fname)
    render_project_mp4(req.scenes, out_path, req.aspect)
    return {"videoUrl": f"/outputs/{fname}"}
""",

    "frontend/package.json": """{
  "name": "horror-toon-studio",
  "version": "1.0.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "vite build"
  },
  "dependencies": {
    "konva": "^9.3.14",
    "react": "^18.3.1",
    "react-dom": "^18.3.1",
    "react-konva": "^18.2.10",
    "use-image": "^1.1.1"
  },
  "devDependencies": {
    "@vitejs/plugin-react": "^4.3.1",
    "vite": "^5.4.0"
  }
}
""",

    "frontend/vite.config.js": """import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8000",
      "/uploads": "http://127.0.0.1:8000",
      "/outputs": "http://127.0.0.1:8000",
    },
  },
});
""",

    "frontend/index.html": """<!DOCTYPE html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>Horror Toon Studio</title>
  </head>
  <body style="margin:0;background:#111;">
    <div id="root"></div>
    <script type="module" src="/src/main.jsx"></script>
  </body>
</html>
""",

    "frontend/src/main.jsx": """import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";

ReactDOM.createRoot(document.getElementById("root")).render(<App />);
""",

    "frontend/src/api.js": """export async function uploadFile(file) {
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch("/api/upload", { method: "POST", body: fd });
  return res.json();
}

export async function generateTTS(text, voiceId) {
  const fd = new FormData();
  fd.append("text", text);
  fd.append("voice_id", voiceId);
  const res = await fetch("/api/tts", { method: "POST", body: fd });
  return res.json();
}

export async function generateStory(prompt) {
  const res = await fetch("/api/story", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ prompt }),
  });
  return res.json();
}

export async function renderMP4(scenes, aspect = "16:9") {
  const res = await fetch("/api/render", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scenes, aspect }),
  });
  return res.json();
}
""",

    "frontend/src/components/StageCanvas.jsx": """import React, { useRef, useEffect } from "react";
import { Stage, Layer, Image as KonvaImage, Transformer } from "react-konva";
import useImage from "use-image";

function BackgroundLayer({ url, width, height }) {
  const [img] = useImage(url);
  return img ? <KonvaImage image={img} width={width} height={height} /> : null;
}

function CharacterSprite({ char, isSelected, onSelect, onChange }) {
  const [img] = useImage(char.url);
  const shapeRef = useRef();
  const trRef = useRef();

  useEffect(() => {
    if (isSelected && trRef.current && shapeRef.current) {
      trRef.current.nodes([shapeRef.current]);
      trRef.current.getLayer().batchDraw();
    }
  }, [isSelected]);

  if (!img) return null;
  return (
    <>
      <KonvaImage
        ref={shapeRef}
        image={img}
        x={char.x}
        y={char.y}
        width={char.width}
        height={char.height}
        draggable
        onClick={onSelect}
        onTap={onSelect}
        onDragEnd={(e) => onChange({ ...char, x: e.target.x(), y: e.target.y() })}
        onTransformEnd={() => {
          const node = shapeRef.current;
          const scaleX = node.scaleX();
          const scaleY = node.scaleY();
          node.scaleX(1);
          node.scaleY(1);
          onChange({
            ...char,
            x: node.x(),
            y: node.y(),
            width: Math.max(40, node.width() * scaleX),
            height: Math.max(40, node.height() * scaleY),
          });
        }}
      />
      {isSelected && <Transformer ref={trRef} />}
    </>
  );
}

export default function StageCanvas({ scene, selectedId, setSelectedId, updateCharacter }) {
  return (
    <div style={{ background: "#0b0b10", border: "1px solid #333", display: "inline-block" }}>
      <Stage
        width={800}
        height={450}
        onMouseDown={(e) => {
          if (e.target === e.target.getStage()) setSelectedId(null);
        }}
        onTouchStart={(e) => {
          if (e.target === e.target.getStage()) setSelectedId(null);
        }}
      >
        <Layer>
          {scene.backgroundUrl && <BackgroundLayer url={scene.backgroundUrl} width={800} height={450} />}
          {scene.characters.map((ch) => (
            <CharacterSprite
              key={ch.id}
              char={ch}
              isSelected={ch.id === selectedId}
              onSelect={() => setSelectedId(ch.id)}
              onChange={updateCharacter}
            />
          ))}
        </Layer>
      </Stage>
    </div>
  );
}
""",

    "frontend/src/App.jsx": """import React, { useState } from "react";
import StageCanvas from "./components/StageCanvas";
import { uploadFile, generateTTS, renderMP4 } from "./api";

const makeScene = (id) => ({
  id,
  backgroundUrl: "",
  backgroundPath: "",
  dialogue: "Raat ke 2 baje haveli ka darwaza apne aap khul gaya...",
  voice: "narrator_hi",
  audioUrl: "",
  audioPath: "",
  characters: [],
});

export default function App() {
  const [scenes, setScenes] = useState([makeScene(1)]);
  const [activeIdx, setActiveIdx] = useState(0);
  const [selectedId, setSelectedId] = useState(null);
  const [videoUrl, setVideoUrl] = useState("");
  const [loading, setLoading] = useState(false);

  const scene = scenes[activeIdx];

  const updateScene = (patch) => {
    setScenes((prev) => prev.map((s, i) => (i === activeIdx ? { ...s, ...patch } : s)));
  };

  const handleUploadBg = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const data = await uploadFile(file);
    updateScene({ backgroundUrl: data.url, backgroundPath: data.path });
  };

  const handleUploadChar = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const data = await uploadFile(file);
    const newChar = {
      id: Date.now(),
      url: data.url,
      imagePath: data.path,
      x: 100,
      y: 180,
      width: 160,
      height: 240,
      startX: 160,
      startY: 280,
      endX: 880,
      endY: 280,
      motion: "walk",
    };
    updateScene({ characters: [...scene.characters, newChar] });
    setSelectedId(newChar.id);
  };

  const handleUploadAudio = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const data = await uploadFile(file);
    updateScene({ audioUrl: data.url, audioPath: data.path });
  };

  const updateCharacter = (updated) => {
    updateScene({
      characters: scene.characters.map((c) => (c.id === updated.id ? updated : c)),
    });
  };

  const selectedChar = scene.characters.find((c) => c.id === selectedId);

  const setKeyframe = (type) => {
    if (!selectedChar) return;
    if (type === "start") {
      updateCharacter({ ...selectedChar, startX: selectedChar.x * 1.6, startY: selectedChar.y * 1.6 });
    } else {
      updateCharacter({ ...selectedChar, endX: selectedChar.x * 1.6, endY: selectedChar.y * 1.6 });
    }
  };

  const handleGenerateVoice = async () => {
    setLoading(true);
    try {
      const res = await generateTTS(scene.dialogue, scene.voice);
      updateScene({ audioUrl: res.url, audioPath: res.path });
    } finally {
      setLoading(false);
    }
  };

  const handleExport = async () => {
    setLoading(true);
    try {
      const res = await renderMP4(scenes, "16:9");
      setVideoUrl(res.videoUrl);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ fontFamily: "sans-serif", background: "#111", color: "#eee", minHeight: "100vh", padding: 16 }}>
      <h2 style={{ margin: "0 0 12px" }}>Horror Toon Studio (Multi-File Full-Stack)</h2>

      <div style={{ display: "flex", flexWrap: "wrap", gap: 20 }}>
        <div style={{ width: 290, display: "flex", flexDirection: "column", gap: 10 }}>
          <label>Background (JPG/PNG): <input type="file" accept="image/*" onChange={handleUploadBg} /></label>
          <label>Add 2D Character (PNG): <input type="file" accept="image/*" onChange={handleUploadChar} /></label>
          <label>Custom Audio (MP3/WAV): <input type="file" accept="audio/*" onChange={handleUploadAudio} /></label>

          {selectedChar && (
            <div style={{ background: "#1d1d26", padding: 10, borderRadius: 6, display: "flex", flexDirection: "column", gap: 8 }}>
              <strong>Selected Character</strong>
              <select
                value={selectedChar.motion}
                onChange={(e) => updateCharacter({ ...selectedChar, motion: e.target.value })}
              >
                <option value="walk">Walk Bounce</option>
                <option value="float">Ghost Float</option>
                <option value="none">Straight Move</option>
              </select>
              <div style={{ display: "flex", gap: 8 }}>
                <button onClick={() => setKeyframe("start")}>Set Start Pos</button>
                <button onClick={() => setKeyframe("end")}>Set End Pos</button>
              </div>
            </div>
          )}

          <textarea
            rows={3}
            value={scene.dialogue}
            onChange={(e) => updateScene({ dialogue: e.target.value })}
          />
          <select value={scene.voice} onChange={(e) => updateScene({ voice: e.target.value })}>
            <option value="narrator_hi">Narrator (Hindi Deep)</option>
            <option value="ghost_hi">Ghost (Hindi Scary)</option>
            <option value="monster_en">Monster (Heavy)</option>
            <option value="human_hi">Human (Normal)</option>
          </select>

          <button onClick={handleGenerateVoice} disabled={loading}>
            {loading ? "Working..." : "Generate AI Voice"}
          </button>
          {scene.audioUrl && <audio controls src={scene.audioUrl} style={{ width: "100%" }} />}

          <hr style={{ borderColor: "#333" }} />
          <button onClick={() => setScenes([...scenes, makeScene(scenes.length + 1)])}>+ Add Scene</button>
          <button
            onClick={handleExport}
            disabled={loading}
            style={{ background: "#c62828", color: "#fff", padding: 10, border: "none", borderRadius: 6, cursor: "pointer" }}
          >
            {loading ? "Rendering MP4..." : "Export HD MP4"}
          </button>
        </div>

        <div>
          <StageCanvas
            scene={scene}
            selectedId={selectedId}
            setSelectedId={setSelectedId}
            updateCharacter={updateCharacter}
          />

          <div style={{ display: "flex", gap: 8, marginTop: 10, flexWrap: "wrap" }}>
            {scenes.map((s, idx) => (
              <button
                key={s.id}
                onClick={() => setActiveIdx(idx)}
                style={{
                  background: idx === activeIdx ? "#c62828" : "#333",
                  color: "#fff",
                  padding: "6px 12px",
                  border: "none",
                  borderRadius: 4,
                }}
              >
                Scene {idx + 1}
              </button>
            ))}
          </div>

          {videoUrl && (
            <div style={{ marginTop: 15 }}>
              <video controls src={videoUrl} width={640} style={{ maxWidth: "100%" }} />
              <div style={{ marginTop: 6 }}>
                <a href={videoUrl} download style={{ color: "#ff8a80" }}>Download MP4</a>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
""",
}

for path, content in files.items():
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)

os.makedirs("backend/uploads", exist_ok=True)
os.makedirs("backend/outputs", exist_ok=True)
print("Done! Saare folders aur files create ho gaye hain.")
