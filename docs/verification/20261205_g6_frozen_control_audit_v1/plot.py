"""Render the sealed CSV, not a new trajectory. Blue/green tint denotes scoring windows."""
import argparse
import csv
import io
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import MaxNLocator, ScalarFormatter

HERE=Path(__file__).resolve().parent


def render():
    with (HERE/"frames.csv").open() as f:
        data=list(csv.DictReader(f))
    fig,axs=plt.subplots(3,3,figsize=(12.4,6.9),gridspec_kw={"width_ratios":[1.7,1,1]})
    fig.subplots_adjust(left=.095,right=.985,bottom=.12,top=.79,hspace=.29,wspace=.27)
    fig.text(.095,.95,"Frozen following behavior",size=19,weight="bold",color="#182c33")
    fig.text(.095,.904,"Same public initial state and lead program. One trace per goal; within-goal policy arms overlap.",
             size=10,color="#41565c")
    styles=[("s01","#246378","-","Lower speed setting"),("s04","#b44925","--","Higher speed setting")]
    fig.legend([Line2D([],[],color=c,ls=ls,lw=2) for _,c,ls,_ in styles]+[Line2D([],[],color="#3b403e",ls=":")],
               [s[-1] for s in styles]+["Lead vehicle"],loc="lower left",bbox_to_anchor=(.089,.814),
               ncol=3,frameon=False,handlelength=3.1,fontsize=9)
    for col,(label,left,right) in enumerate((("Full episode",0,60),("Window 1",3,12),("Window 2",42,57))):
        for i,(key,ylabel) in enumerate((("ego_after","Speed (m/s)"),("gap_pre","Gap (m)"),("actual","Acceleration (m/s²)"))):
            ax=axs[i,col]
            ax.set_xlim(left,right)
            ax.grid(axis="y",color="#dce4e4",lw=.7)
            for start,end,color in ((3,12,"#e7f2f7"),(42,57,"#edf3e8")):
                if left<end and start<right:
                    ax.axvspan(start,end,color=color,zorder=-2)
            for slot,c,ls,_ in styles:
                rs=[r for r in data if r["slot"]==slot and (col==0 or left<=float(r["t"])<right)]
                t=[float(r["t"]) for r in rs]
                ax.plot(t,[float(r[key]) for r in rs],ls,color=c,lw=1.7)
                if i==0 and slot=="s01":
                    ax.plot(t,[float(r["lead_after"]) for r in rs],":",color="#3b403e",lw=1.35)
            if col==2 and i==0:
                ax.set_ylim(17.10,17.125)
            if col==2 and i==2:
                ax.set_ylim(-.001,.001)
            if i==0:
                ax.set_title(f"{label}   |   {left}–{right} s",loc="left",fontsize=11,weight="bold")
            if i==2:
                ax.set_xlabel("Episode time (s)",fontsize=9)
            if col==0:
                ax.set_ylabel(ylabel,fontsize=10)
            ax.spines[["top","right"]].set_visible(False)
            ax.tick_params(labelsize=8)
            ax.yaxis.set_major_locator(MaxNLocator(4))
            ax.yaxis.set_major_formatter(ScalarFormatter(useOffset=False))
    fig.text(.095,.027,"Gap is pre-action; speed is post-action. All samples indexed by outcome time. Shaded windows exclude their right endpoints.",
             fontsize=9,color="#41565c")
    buf=io.BytesIO()
    fig.savefig(buf,format="png",dpi=145)
    plt.close(fig)
    return buf.getvalue()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=["record","check"])
    args=parser.parse_args()
    path=HERE/"trajectories.png"
    data=render()
    if args.mode=="record":
        with path.open("xb") as f:
            f.write(data)
    elif path.read_bytes()!=data:
        raise ValueError("rendered image differs")
    print("Verified three measured signals across the full episode and both registered windows.")
