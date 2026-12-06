//! Draw a title over gray as a PPM, to look at: title_sample <out.ppm> [json]
fn main() {
    let a: Vec<String> = std::env::args().collect();
    let spec = a.get(2).map(|j| serde_json::from_str(j).unwrap()).unwrap_or(serde_json::json!({}));
    let t = title::Title::from_json(&spec).unwrap();
    let (w, h) = (1920u32, 1080u32);
    title::draw(&t, (w, h)).unwrap();
    let start = std::time::Instant::now();
    let d = title::draw(&t, (w, h)).unwrap();
    for size in [(1920, 1080), (3840, 2160)] {
        let s = std::time::Instant::now();
        title::draw(&t, size).unwrap();
        eprintln!("{size:?}: {:.1} ms", s.elapsed().as_secs_f64() * 1e3);
    }
    eprintln!("drawn {}x{} at {},{} in {:.1} ms ({})", d.width, d.height, d.x, d.y, start.elapsed().as_secs_f64() * 1e3, d.layout.family);
    let mut img = vec![90u8; (w * h * 3) as usize];
    for y in 0..d.height {
        for x in 0..d.width {
            let p = &d.rgba[((y * d.width + x) * 4) as usize..][..4];
            let (cx, cy) = (x as i32 + d.x, y as i32 + d.y);
            let o = ((cy as u32 * w + cx as u32) * 3) as usize;
            for c in 0..3 {
                let a = p[3] as f32 / 255.0;
                img[o + c] = (p[c] as f32 * a + img[o + c] as f32 * (1.0 - a)).round() as u8;
            }
        }
    }
    let mut out = format!("P6\n{w} {h}\n255\n").into_bytes();
    out.extend(img);
    std::fs::write(&a[1], out).unwrap();
}
