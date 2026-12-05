import json,sys
p='data/applied.json'; d=json.load(open(p,encoding='utf-8-sig'))
co,title,url,cv=sys.argv[1:5]
d.setdefault('applied_companies',{}).setdefault(co,{'roles':[]})['roles'].append({'title':title,'url':url,'applied':'2026-12-05','by':'Claude (Chrome)','cv':cv,'status':'applied'})
json.dump(d,open(p,'w',encoding='utf-8'),indent=2,ensure_ascii=False); print('logged',co)
