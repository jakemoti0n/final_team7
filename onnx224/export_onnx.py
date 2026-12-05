import os, json, torch, timm, onnx, onnxruntime as ort
import numpy as np
W='/home/hg/Documents/Recycle-New/onnx224/weights'
O='/home/hg/Documents/Recycle-New/onnx224'
os.makedirs(O+'/model',exist_ok=True)
MEAN=[0.485,0.456,0.406]; STD=[0.229,0.224,0.225]; SZ=224
heads=['glass_color_4class','pet_state','plastic_state','vinyl_state','paper_state','cup_state','foam_sort','can_state']
rep={}
for h in heads:
  cfg=json.load(open(f'{W}/{h}.config.json'))
  ncls=len(cfg['classes'])
  ckpt=torch.load(f'{W}/{h}.pth',map_location='cpu')
  sd=ckpt.get('model_state_dict',ckpt)
  c2i=ckpt.get('class_to_idx') or {c:i for i,c in enumerate(cfg['classes'])}
  ncls=len(c2i)
  m=timm.create_model('efficientnet_lite0.ra_in1k',pretrained=False,num_classes=ncls)
  m.load_state_dict(sd)
  m.eval()
  dummy=torch.randn(1,3,SZ,SZ)
  op=f'{O}/model/efficientnet_lite0_{h}.onnx'
  torch.onnx.export(m,dummy,op,input_names=['input'],output_names=['logits'],
    dynamic_axes={'input':{0:'batch'},'logits':{0:'batch'}},opset_version=17)
  onnx.checker.check_model(op)
  with torch.no_grad(): ref=m(dummy).numpy()
  sess=ort.InferenceSession(op,providers=['CPUExecutionProvider'])
  got=sess.run(None,{'input':dummy.numpy()})[0]
  md=np.max(np.abs(ref-got))
  top_ref,top_got=int(ref.argmax(1)[0]),int(got.argmax(1)[0])
  ok = md<1e-4 and top_ref==top_got
  rep[h]={'max_abs_diff':float(md),'top1_match':bool(top_ref==top_got),'ok':bool(ok)}
  print(f'{h}: maxdiff={md:.2e} top1={top_ref}=={top_got} {"OK" if ok else "FAIL"}',flush=True)
  json.dump({'head':h,'classes':[c for c,_ in sorted(c2i.items(),key=lambda kv:kv[1])],'class_to_idx':c2i,
    'image_size':SZ,'mean':MEAN,'std':STD,'interpolation':'bicubic','model':'efficientnet_lite0.ra_in1k',
    'source':'runs2 best (224px)'},open(f'{O}/model/efficientnet_lite0_{h}.json','w'),indent=1,ensure_ascii=False)
json.dump(rep,open(f'{O}/verify_report.json','w'),indent=1)
print('ALL OK' if all(v['ok'] for v in rep.values()) else 'FAILURES PRESENT')
