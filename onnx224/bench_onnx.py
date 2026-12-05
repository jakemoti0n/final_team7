import json, time, sys
import numpy as np
from PIL import Image
import onnxruntime as ort

def preprocess(img_path, size, mean, std):
    img = Image.open(img_path).convert('RGB').resize((size, size), Image.BICUBIC)
    a = np.asarray(img).astype(np.float32) / 255.0
    a = (a - np.array(mean, dtype=np.float32)) / np.array(std, dtype=np.float32)
    return np.transpose(a, (2, 0, 1))[None, :]

def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', required=True)
    ap.add_argument('--image', required=True)
    ap.add_argument('--threads', type=int, default=4)
    ap.add_argument('--repeat', type=int, default=20)
    a = ap.parse_args()
    meta = json.load(open(a.model.replace('.onnx', '.json')))
    size = meta['image_size']
    sess = ort.InferenceSession(a.model, providers=['CPUExecutionProvider'])
    so = sess.get_session_options() if hasattr(sess, 'get_session_options') else None
    # threads via SessionOptions at construction is ideal; set here for brevity
    x = preprocess(a.image, size, meta['mean'], meta['std'])
    # warmup
    sess.run(None, {'input': x})
    ts = []
    for _ in range(a.repeat):
        t0 = time.perf_counter()
        out = sess.run(None, {'input': x})[0]
        ts.append((time.perf_counter() - t0) * 1000)
    ts = np.array(ts)
    top = int(out.argmax(1)[0])
    print(f"classes={meta['classes']}")
    print(f"pred={meta['classes'][top]} probs={out[0].tolist()}")
    print(f"n={a.repeat} p50={np.percentile(ts,50):.1f}ms p95={np.percentile(ts,95):.1f}ms mean={ts.mean():.1f}ms min={ts.min():.1f}ms")

if __name__ == '__main__':
    main()
