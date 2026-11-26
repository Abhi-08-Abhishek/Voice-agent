export interface ModelOption {
  id: string;
  name: string;
  description: string;
  badge?: string;
  isDefault?: boolean;
}

export interface VoiceOption {
  id: string;
  name: string;
  gender: "female" | "male" | "neutral";
  accent?: string;
  description?: string;
  isDefault?: boolean;
}

export interface ProviderCatalogItem {
  key: string;
  name: string;
  description: string;
  supportedCategories: ("stt" | "tts" | "llm" | "realtime")[];
  sttModels?: ModelOption[];
  ttsModels?: ModelOption[];
  ttsVoices?: VoiceOption[];
  llmModels?: ModelOption[];
  realtimeModels?: ModelOption[];
  realtimeVoices?: VoiceOption[];
}

export const PROVIDER_CATALOG: Record<string, ProviderCatalogItem> = {
  groq: {
    key: "groq",
    name: "Groq",
    description: "Ultra-fast LPU inference for LLM, Whisper STT, and Canopy Labs TTS",
    supportedCategories: ["llm", "stt", "tts"],
    sttModels: [
      {
        id: "whisper-large-v3-turbo",
        name: "Whisper Large v3 Turbo",
        description: "Ultra-fast streaming transcription with multilingual support",
        badge: "Recommended",
        isDefault: true,
      },
      {
        id: "whisper-large-v3",
        name: "Whisper Large v3",
        description: "High-accuracy multilingual Whisper",
      },
    ],
    ttsModels: [
      {
        id: "canopylabs/orpheus-v1-english",
        name: "Canopy Labs Orpheus (English)",
        description: "Conversational low-latency English speech synthesis",
        badge: "English Only",
        isDefault: true,
      },
    ],
    ttsVoices: [
      { id: "autumn", name: "Autumn", gender: "female", description: "Warm, engaging conversational tone", isDefault: true },
      { id: "diane", name: "Diane", gender: "female", description: "Professional, crisp executive tone" },
      { id: "austin", name: "Austin", gender: "male", description: "Dynamic, friendly sales advisor" },
      { id: "troy", name: "Troy", gender: "male", description: "Calm, authoritative narrator" },
    ],
    llmModels: [
      {
        id: "openai/gpt-oss-120b",
        name: "GPT-OSS 120B",
        description: "Verified active on Groq token — 120B Flagship sales reasoning",
        badge: "Recommended",
        isDefault: true,
      },
      {
        id: "openai/gpt-oss-20b",
        name: "GPT-OSS 20B",
        description: "Fast 20B reasoning model with sub-100ms response time",
        badge: "Ultra Fast",
      },
      {
        id: "qwen/qwen3.8-27b",
        name: "Qwen 3.8 27B",
        description: "Multilingual conversational & sales logic model",
      },
    ],
  },

  sarvam: {
    key: "sarvam",
    name: "Sarvam AI",
    description: "State-of-the-art conversational AI built natively for Indian languages",
    supportedCategories: ["stt", "tts", "llm"],
    sttModels: [
      {
        id: "saaras:v4",
        name: "Saaras v4",
        description: "Best-in-class Indian English, Hindi, and Hinglish speech recognition",
        badge: "Recommended",
        isDefault: true,
      },
      {
        id: "saaras:v2",
        name: "Saaras v2",
        description: "Legacy stable Indian speech recognition",
      },
    ],
    ttsModels: [
      {
        id: "bulbul:v3",
        name: "Bulbul v3",
        description: "Expressive native Hindi & Hinglish voice synthesis",
        badge: "Recommended",
        isDefault: true,
      },
      {
        id: "bulbul:v2",
        name: "Bulbul v2",
        description: "Standard Indic speech synthesis",
      },
    ],
    ttsVoices: [
      { id: "kavya", name: "Kavya", gender: "female", accent: "Hindi / Hinglish", description: "Warm, professional conversational advisor", isDefault: true },
      { id: "priya", name: "Priya", gender: "female", accent: "Indian English", description: "Clear, modern professional tone" },
      { id: "ritu", name: "Ritu", gender: "female", accent: "Hindi", description: "Polite, empathetic tone" },
      { id: "shreya", name: "Shreya", gender: "female", accent: "Hindi / Hinglish", description: "Lively, expressive sales advisor" },
      { id: "aditya", name: "Aditya", gender: "male", accent: "Hindi / Hinglish", description: "Confident, friendly sales advisor" },
      { id: "rohan", name: "Rohan", gender: "male", accent: "Indian English", description: "Authoritative executive tone" },
      { id: "amit", name: "Amit", gender: "male", accent: "Hindi", description: "Formal, respectful advisory tone" },
      { id: "shubh", name: "Shubh", gender: "male", accent: "Hindi / Hinglish", description: "Energetic, clear narrator" },
    ],
    llmModels: [
      {
        id: "sarvam-105b-conversations",
        name: "Sarvam 105B Conversations",
        description: "105B parameter conversational LLM tuned for Indian cultural nuance",
        badge: "Recommended",
        isDefault: true,
      },
      {
        id: "sarvam-2b",
        name: "Sarvam 2B",
        description: "Lightweight conversational model",
      },
    ],
  },

  cartesia: {
    key: "cartesia",
    name: "Cartesia",
    description: "State-space streaming voice engine with ultra-low latency (<100ms)",
    supportedCategories: ["tts", "stt"],
    sttModels: [
      {
        id: "ink-whisper",
        name: "Cartesia Ink STT",
        description: "Low latency streaming audio recognition",
        isDefault: true,
      },
    ],
    ttsModels: [
      {
        id: "sonic-3",
        name: "Sonic 3",
        description: "Next-gen ultra-realistic expressive voice synthesis",
        badge: "Recommended",
        isDefault: true,
      },
      {
        id: "sonic-multilingual",
        name: "Sonic Multilingual",
        description: "Multilingual low latency speech",
      },
    ],
    ttsVoices: [
      { id: "248be419-c632-4f23-adf1-5324ed7dbf10", name: "British Lady", gender: "female", accent: "en-GB", description: "Crisp, polite corporate executive", isDefault: true },
      { id: "a0e99841-438c-4a64-b679-ae501e7d6091", name: "Barbershop Man", gender: "male", accent: "en-US", description: "Deep, trustworthy sales tone" },
      { id: "79a125e8-cd45-4c13-8a67-188112f4dd22", name: "Friendly Reading Man", gender: "male", accent: "en-US", description: "Warm, empathetic conversational male" },
      { id: "694f12bc-c40d-4370-80c7-0172e84d0b6b", name: "Helpful Woman", gender: "female", accent: "en-US", description: "Friendly customer support specialist" },
      { id: "default", name: "Default Sonic Voice", gender: "neutral", description: "Standard Cartesia default voice" },
    ],
  },

  elevenlabs: {
    key: "elevenlabs",
    name: "ElevenLabs",
    description: "Industry-leading hyper-realistic multilingual speech synthesis",
    supportedCategories: ["tts"],
    ttsModels: [
      {
        id: "eleven_multilingual_v2",
        name: "Eleven Multilingual v2",
        description: "Expressive human-like speech across 29 languages including Hindi",
        badge: "Recommended",
        isDefault: true,
      },
      {
        id: "eleven_turbo_v2_5",
        name: "Eleven Turbo v2.5",
        description: "Low-latency streaming model optimized for conversational agents",
        badge: "Lowest Latency",
      },
    ],
    ttsVoices: [
      { id: "21m00Tcm4TlvDq8ikWAM", name: "Rachel", gender: "female", accent: "en-US", description: "Calm, conversational, friendly", isDefault: true },
      { id: "pNInz6obpgDQGcFmaJgB", name: "Adam", gender: "male", accent: "en-US", description: "Deep, assertive corporate sales" },
      { id: "EXAVITQu4vr4xnSDxMaL", name: "Bella", gender: "female", accent: "en-US", description: "Cheerful, engaging customer advisor" },
      { id: "ErXwobaYiN019PkySvjV", name: "Antoni", gender: "male", accent: "en-US", description: "Well-rounded, pleasant narrator" },
      { id: "default", name: "Default Account Voice", gender: "neutral", description: "Default voice set in ElevenLabs dashboard" },
    ],
  },

  deepgram: {
    key: "deepgram",
    name: "Deepgram",
    description: "Specialized enterprise real-time streaming speech-to-text",
    supportedCategories: ["stt"],
    sttModels: [
      {
        id: "nova-3",
        name: "Nova-3",
        description: "Lowest latency and highest accuracy transcription",
        badge: "Recommended",
        isDefault: true,
      },
      {
        id: "nova-2",
        name: "Nova-2",
        description: "High-accuracy real-time speech recognition",
      },
      {
        id: "nova-2-general",
        name: "Nova-2 General",
        description: "Optimized for phone audio and noisy call environments",
      },
    ],
  },

  openai: {
    key: "openai",
    name: "OpenAI",
    description: "GPT models and GPT-Realtime multimodal conversational models",
    supportedCategories: ["llm", "realtime", "stt", "tts"],
    sttModels: [
      {
        id: "whisper-1",
        name: "Whisper-1",
        description: "OpenAI REST Whisper speech transcription",
        isDefault: true,
      },
    ],
    ttsModels: [
      {
        id: "tts-1",
        name: "TTS-1",
        description: "Standard real-time voice synthesis",
        isDefault: true,
      },
      {
        id: "tts-1-hd",
        name: "TTS-1 HD",
        description: "High-definition expressive speech synthesis",
      },
    ],
    ttsVoices: [
      { id: "alloy", name: "Alloy", gender: "neutral", description: "Balanced, versatile", isDefault: true },
      { id: "echo", name: "Echo", gender: "male", description: "Smooth, warm" },
      { id: "fable", name: "Fable", gender: "male", description: "British, formal" },
      { id: "onyx", name: "Onyx", gender: "male", description: "Deep, resonant" },
      { id: "nova", name: "Nova", gender: "female", description: "Friendly, natural" },
      { id: "shimmer", name: "Shimmer", gender: "female", description: "Expressive, clear" },
    ],
    llmModels: [
      {
        id: "gpt-4o-mini",
        name: "GPT-4o Mini",
        description: "Fast, intelligent, and cost-effective conversational sales brain",
        badge: "Recommended",
        isDefault: true,
      },
      {
        id: "gpt-4o",
        name: "GPT-4o",
        description: "Flagship multimodal reasoning model",
      },
      {
        id: "gpt-3.5-turbo",
        name: "GPT-3.5 Turbo",
        description: "Legacy fast conversational model",
      },
    ],
    realtimeModels: [
      {
        id: "gpt-realtime",
        name: "GPT Realtime",
        description: "Native speech-to-speech multimodal API",
        badge: "Recommended",
        isDefault: true,
      },
      {
        id: "gpt-4o-realtime-preview",
        name: "GPT-4o Realtime Preview",
        description: "Preview multimodal realtime voice model",
      },
    ],
    realtimeVoices: [
      { id: "alloy", name: "Alloy", gender: "neutral", isDefault: true },
      { id: "ash", name: "Ash", gender: "male" },
      { id: "ballad", name: "Ballad", gender: "female" },
      { id: "coral", name: "Coral", gender: "female" },
      { id: "echo", name: "Echo", gender: "male" },
      { id: "sage", name: "Sage", gender: "female" },
      { id: "shimmer", name: "Shimmer", gender: "female" },
      { id: "verse", name: "Verse", gender: "neutral" },
    ],
  },

  google: {
    key: "google",
    name: "Google Gemini",
    description: "Gemini 2.5/2.0 Flash models and Gemini Live real-time multimodal audio",
    supportedCategories: ["llm", "realtime", "tts"],
    ttsModels: [
      {
        id: "cloud-tts",
        name: "Google Journey & Wavenet TTS",
        description: "Google Cloud neural text-to-speech",
        isDefault: true,
      },
    ],
    ttsVoices: [
      { id: "en-US-Journey-D", name: "Journey-D (US Male)", gender: "male", accent: "en-US", isDefault: true },
      { id: "en-US-Journey-F", name: "Journey-F (US Female)", gender: "female", accent: "en-US" },
      { id: "en-IN-Wavenet-A", name: "Wavenet-A (IN Female)", gender: "female", accent: "en-IN" },
      { id: "en-IN-Wavenet-B", name: "Wavenet-B (IN Male)", gender: "male", accent: "en-IN" },
      { id: "hi-IN-Wavenet-A", name: "Wavenet-A (Hindi Female)", gender: "female", accent: "hi-IN" },
      { id: "hi-IN-Wavenet-B", name: "Wavenet-B (Hindi Male)", gender: "male", accent: "hi-IN" },
    ],
    llmModels: [
      {
        id: "gemini-2.5-flash",
        name: "Gemini 2.5 Flash",
        description: "Ultra-fast response with high reasoning capability",
        badge: "Recommended",
        isDefault: true,
      },
      {
        id: "gemini-2.0-flash",
        name: "Gemini 2.0 Flash",
        description: "Low-latency streaming generation",
      },
      {
        id: "gemini-1.5-flash",
        name: "Gemini 1.5 Flash",
        description: "Standard fast multimodal model",
      },
      {
        id: "gemini-1.5-pro",
        name: "Gemini 1.5 Pro",
        description: "Complex reasoning with large context window",
      },
    ],
    realtimeModels: [
      {
        id: "gemini-2.0-flash-live-001",
        name: "Gemini 2.0 Flash Live",
        description: "Native speech-to-speech streaming LiveKit session",
        badge: "Recommended",
        isDefault: true,
      },
    ],
    realtimeVoices: [
      { id: "Puck", name: "Puck", gender: "male", description: "Engaging and playful", isDefault: true },
      { id: "Charon", name: "Charon", gender: "male", description: "Deep and steady" },
      { id: "Kore", name: "Kore", gender: "female", description: "Calm and soothing" },
      { id: "Fenrir", name: "Fenrir", gender: "male", description: "Strong and energetic" },
      { id: "Aoede", name: "Aoede", gender: "female", description: "Melodic and friendly" },
    ],
  },
};
