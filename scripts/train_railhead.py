"""Rebuild the running-surface classifier from the authors' extracted dataset."""
import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

import cv2
import joblib
import numpy as np
from sklearn.ensemble import ExtraTreesClassifier
from sklearn.metrics import classification_report, confusion_matrix
from sklearn.model_selection import StratifiedGroupKFold

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from src.railhead import CLASSES, features, pixels


def grouped_frames(files,samples):
    parent=list(range(len(files)))
    seen={}
    def root(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]
            i=parent[i]
        return i
    for i,(file,image) in enumerate(zip(files,samples)):
        prefix,number=re.fullmatch(r"(.+)_(\d+)",file.stem).groups()
        tiny=cv2.resize(image[:,:,0],(32,32),interpolation=cv2.INTER_AREA)
        key=min(np.ascontiguousarray(v).tobytes() for v in (tiny,tiny[::-1],tiny[:,::-1],tiny[::-1,::-1]))
        for identity in ((prefix,int(number)//40),hashlib.sha256(key).digest()):
            if identity in seen:
                parent[root(i)]=root(seen[identity])
            seen[identity]=i
    return np.array([root(i) for i in range(len(files))])


def archive_views(bank,split,limit):
    with zipfile.ZipFile(bank) as archive:
        files=sorted(n for n in archive.namelist() if f"/{split}/images/" in n and n.lower().endswith(".jpg"))
        subset=np.random.default_rng(42).choice(files,min(limit,len(files)),replace=False)
        return np.asarray([features(pixels(archive.read(n))[0]) for n in subset])


def train(data,bank,out):
    files=[p for c in CLASSES for p in sorted((data/c).glob("*.jpg"))]
    if set(p.parent.name for p in files)!=set(CLASSES):
        raise ValueError("Select the extracted RailSurfaceDataset directory with all four folders.")
    y=np.array([CLASSES.index(p.parent.name) for p in files])
    samples=[pixels(p.read_bytes())[0] for p in files]
    x=np.asarray([features(sample) for sample in samples])
    groups=grouped_frames(files,samples)
    folds=[test for _,test in StratifiedGroupKFold(5,shuffle=True,random_state=37).split(x,y,groups)]
    training,val,test=np.concatenate(folds[2:]),folds[1],folds[0]
    assert not set(groups[training]) & set(groups[val]) and not set(groups[test]) & set(groups[np.r_[training,val]])
    clf=ExtraTreesClassifier(n_estimators=200,min_samples_leaf=1,max_features="sqrt",class_weight="balanced",
                             random_state=37,n_jobs=2).fit(x[training],y[training])
    neg=archive_views(bank,"train",650)
    view=ExtraTreesClassifier(n_estimators=80,min_samples_leaf=2,class_weight="balanced",random_state=39,n_jobs=2)
    view.fit(np.vstack([neg,x[training]]),np.r_[np.zeros(len(neg)),np.ones(len(training))])
    bundle=dict(classifier=clf,view=view,score_threshold=.55,view_threshold=.85)
    out.mkdir(parents=True,exist_ok=True)
    joblib.dump(bundle,out/"railhead.joblib",compress=3)
    def metrics(ids):
        votes=clf.predict_proba(x[ids])
        labels=votes.argmax(1)
        accepted=(votes.max(1)>=bundle["score_threshold"]) & (view.predict_proba(x[ids])[:,1]>=bundle["view_threshold"])
        return dict(images=len(ids),accepted=int(accepted.sum()),correct=int(sum(labels==y[ids])),
                    accepted_correct=int(sum(accepted & (labels==y[ids]))),
                    confusion=confusion_matrix(y[ids],labels,labels=range(4)).tolist(),
                    report=classification_report(y[ids],labels,labels=range(4),target_names=CLASSES,output_dict=True,zero_division=0),
                    accepted_by_class=[int(sum(accepted & (y[ids]==j))) for j in range(4)],
                    accepted_correct_by_class=[int(sum(accepted & (y[ids]==j) & (labels==j))) for j in range(4)])
    transfer=archive_views(bank,"test",310)
    report=dict(classes=CLASSES,counts=np.bincount(y).tolist(),train=len(training),validation=metrics(val),test=metrics(test),
                archive_views=len(transfer),archive_accepted=int(sum(view.predict_proba(transfer)[:,1]>=bundle["view_threshold"])))
    (out/"railhead_metrics.json").write_text(json.dumps(report,indent=2))
    print(report["test"],flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("dataset",type=Path)
    parser.add_argument("--photo-bank",type=Path,default=ROOT/"data/photos.zip")
    parser.add_argument("--output",type=Path,default=ROOT/"models")
    args=parser.parse_args()
    train(args.dataset,args.photo_bank,args.output)
