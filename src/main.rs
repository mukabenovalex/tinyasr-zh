use std::time::Instant;
use tinyasr::{Event, Models, Options, Session, Transcription, Word, DEFAULT_BEAM};

fn read_wav_16k_mono(path: &str) -> Result<Vec<f32>, String> {
    let b = std::fs::read(path).map_err(|e| e.to_string())?;
    if b.len() < 12 || &b[0..4] != b"RIFF" || &b[8..12] != b"WAVE" {
        return Err("not a RIFF/WAVE file".into());
    }
    let mut pos = 12;
    let (mut fmt_ok, mut channels, mut rate, mut bits) = (false, 0u16, 0u32, 0u16);
    while pos + 8 <= b.len() {
        let id = &b[pos..pos + 4];
        let size = u32::from_le_bytes(b[pos + 4..pos + 8].try_into().unwrap()) as usize;
        let start = pos + 8;
        if start + size > b.len() {
            break;
        }
        if id == b"fmt " {
            let tag = u16::from_le_bytes(b[start..start + 2].try_into().unwrap());
            channels = u16::from_le_bytes(b[start + 2..start + 4].try_into().unwrap());
            rate = u32::from_le_bytes(b[start + 4..start + 8].try_into().unwrap());
            bits = u16::from_le_bytes(b[start + 14..start + 16].try_into().unwrap());
            fmt_ok = tag == 1;
        } else if id == b"data" {
            if !fmt_ok || channels != 1 || rate != 16000 || bits != 16 {
                return Err(format!(
                    "need 16-bit PCM mono 16 kHz, got tag={fmt_ok} ch={channels} rate={rate} bits={bits}"
                ));
            }
            return Ok(b[start..start + size]
                .chunks_exact(2)
                .map(|c| i16::from_le_bytes([c[0], c[1]]) as f32 / 32768.0)
                .collect());
        }
        pos = start + size + (size & 1);
    }
    Err("no data chunk".into())
}

fn join_words(ws: &[Word]) -> String {
    let mut out = String::new();
    for w in ws {
        if !out.is_empty() && !w.join {
            out.push(' ');
        }
        out.push_str(&w.text);
    }
    out
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let get = |flag: &str, def: &str| -> String {
        args.iter()
            .position(|a| a == flag)
            .and_then(|i| args.get(i + 1))
            .cloned()
            .unwrap_or_else(|| def.to_string())
    };
    let explicit_model = args.iter().any(|a| a == "--model");
    let vad = get("--vad", "models/silero_vad.onnx");
    let lang_arg = get("--lang", "ru");
    let wav = get("--wav", "audio/ru_16k.wav");
    let mode = get("--mode", "file");
    let threads: usize = get("--threads", "4").parse().unwrap();
    let beam: usize = get("--beam", &DEFAULT_BEAM.to_string()).parse().unwrap();

    let pcm = read_wav_16k_mono(&wav).unwrap();
    let dur = pcm.len() as f32 / tinyasr::SAMPLE_RATE as f32;

    let lang = if lang_arg == "auto" {
        let lid_path = get("--lid", "models/tinylid.bin");
        let fallback = get("--fallback-lang", "ru");
        let cands_str = get("--candidates", "ru,zh-Hans");
        let cands: Vec<&str> = cands_str.split(',').map(|s| s.trim()).filter(|s| !s.is_empty()).collect();
        let mut lid = tinyasr::lid::Model::from_file(&lid_path).expect("load tinylid");
        let vad_bytes = std::fs::read(&vad).expect("read vad for tinylid");
        lid.set_vad(&vad_bytes).expect("set vad for tinylid");
        lid.set_threads(threads);
        let t_lid = Instant::now();
        let det = lid.detect(&pcm, &cands);
        let dt_lid = t_lid.elapsed().as_secs_f32() * 1000.0;
        match det {
            Some((code, p)) if p >= 0.4 => {
                println!("[tinylid] detected {code} (p={p:.3}) in {dt_lid:.0}ms");
                code
            }
            other => {
                println!("[tinylid] unsure ({other:?}) in {dt_lid:.0}ms, fallback to {fallback}");
                fallback
            }
        }
    } else {
        lang_arg
    };

    let default_model = if lang.starts_with("zh") { "models/zh.tzf" } else { "models/en-ru-uk.tzf" };
    let model = if explicit_model { get("--model", default_model) } else { default_model.to_string() };

    let t0 = Instant::now();
    let mut models = Models::load_file(&model, &vad).unwrap_or_else(|e| {
        eprintln!("failed to load {model}: {e} (lib version {}; run scripts/fetch_models.py)", tinyasr::version());
        std::process::exit(1);
    });
    models.set_threads(threads);
    println!("load: {:.2}s, langs={:?}, chunk={}ms", t0.elapsed().as_secs_f32(), models.langs(), models.chunk_ms());

    match mode.as_str() {
        "file" => {
            let t1 = Instant::now();
            let mut tr = Transcription::new(&models, &lang, beam).unwrap();
            for chunk in pcm.chunks(16000) {
                tr.push(chunk);
            }
            tr.finish();
            let mut all = Vec::new();
            for piece in tr {
                all.extend(piece);
            }
            let dt = t1.elapsed().as_secs_f32();
            println!("TEXT: {}", join_words(&all));
            println!("time: {dt:.3}s | audio: {dur:.2}s | RTF: {:.3} ({:.1}x realtime)", dt / dur, dur / dt);
        }
        _ => {
            let t1 = Instant::now();
            let mut s = Session::new(&models, &lang, Options { beam, ..Default::default() }).unwrap();
            let step = (models.chunk_ms() as usize) * 16;
            let mut committed = String::new();
            for chunk in pcm.chunks(step.max(160)) {
                for e in s.push(chunk) {
                    match e {
                        Event::Commit(w) => {
                            let c = join_words(&w);
                            println!("[commit] {c}");
                            if !c.is_empty() {
                                if !committed.is_empty() && !w[0].join {
                                    committed.push(' ');
                                }
                                committed.push_str(&c);
                            }
                        }
                        Event::Partial { open, tail } => {
                            let mut u = open;
                            u.extend(tail);
                            println!("[partial] {}", join_words(&u));
                        }
                        Event::Eou { at, p } => println!("[eou] at={at:.2}s p={p:.2}"),
                        _ => {}
                    }
                }
            }
            for e in s.finish() {
                if let Event::Commit(w) = e {
                    let c = join_words(&w);
                    println!("[commit] {c}");
                    if !c.is_empty() {
                        if !committed.is_empty() && !w[0].join {
                            committed.push(' ');
                        }
                        committed.push_str(&c);
                    }
                }
            }
            let dt = t1.elapsed().as_secs_f32();
            println!("COMMITTED: {committed}");
            println!("total time: {dt:.3}s | audio: {dur:.2}s | RTF: {:.3}", dt / dur);
        }
    }
}
