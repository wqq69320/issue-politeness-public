from pathlib import Path
import os
import numpy as np
import pandas as pd
from scipy import stats
P=Path(__file__).resolve().parent
os.environ.setdefault('MPLCONFIGDIR',str(P/'plot_cache'))
import matplotlib
matplotlib.use('Agg')
from matplotlib import pyplot as plt, font_manager
from matplotlib.ticker import PercentFormatter,MaxNLocator
R=P/'results'
BLUE='#225ca1';ORANGE='#bc5128';INK='#182e41';GRAY='#506170';GRID='#d8e0e5'
def style():
    for f in ['/System/Library/Fonts/AppleSDGothicNeo.ttc','/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc']:
        if Path(f).exists():
            font_manager.fontManager.addfont(f)
            plt.rcParams['font.family']=[font_manager.FontProperties(fname=f).get_name(),'DejaVu Sans']
            break
    plt.rcParams.update({'font.size':11,'axes.unicode_minus':False,'text.color':INK,'axes.labelcolor':GRAY,
      'xtick.color':GRAY,'ytick.color':INK,'axes.spines.top':False,'axes.spines.right':False,'axes.spines.left':False,
      'axes.edgecolor':GRID,'axes.titleweight':'bold','savefig.facecolor':'white','figure.facecolor':'white'})
def interval(ax,values,names,ref,color,xlabel):
    ax.axvline(ref,color='#8c9ba7',ls='--',lw=1,zorder=0)
    for j,((est,low,hi),name) in enumerate(zip(values,names)):
        y=len(names)-1-j
        ax.errorbar(est,y,xerr=[[est-low],[hi-est]],fmt='o',color=color,capsize=4,elinewidth=2.0,ms=7)
    ax.set_yticks(range(len(names)),names[::-1]);ax.set_ylim(-.65,len(names)-.35)
    ax.tick_params(axis='y',length=0,pad=7);ax.set_xlabel(xlabel,labelpad=10);ax.xaxis.set_major_locator(MaxNLocator(5))
    ax.grid(axis='x',color=GRID,lw=.6,alpha=.6);ax.set_axisbelow(True)
def title(fig,head,sub):
    fig.text(.04,.965,head,size=20,weight='bold',va='top');fig.text(.04,.887,sub,size=11,color=GRAY,va='top')
def make():
    style()
    plots=R/'figures';plots.mkdir(exist_ok=True)
    classic=R/'classic'
    old=pd.read_csv(R/'baseline_comparison.csv')
    w=pd.read_csv(R/'weighted'/'estimates.csv')
    cluster=pd.read_csv(R/'cluster_check.csv')
    adj=pd.read_csv(classic/'pooled_models.csv')
    freq=pd.read_csv(classic/'project_frequency.csv').query("cohort=='novel_projects'")
    cor=pd.read_csv(classic/'correlations.csv').query("cohort=='novel_projects' and outcome=='resp_7d'")
    fig,(ax,bx)=plt.subplots(1,2,figsize=(11.8,4.65))
    fig.subplots_adjust(left=.115,right=.97,bottom=.25,top=.70,wspace=.60)
    title(fig,'정중함 점수와 7일 이내 응답','왼쪽은 기존 연구와 동일한 로지스틱 모형, 오른쪽은 추출 확률을 반영한 확률표본 추정이다.')
    aa=old.query("cohort=='original4' and response=='resp_7d'").iloc[0]
    bb=cluster.query("cohort=='new210' and outcome=='resp_7d'").iloc[0]
    cc=old.query("cohort=='original4_and_new210' and response=='resp_7d'").iloc[0]
    interval(ax,[(aa.OR,aa.lo,aa.hi),(bb.estimate,bb.lo,bb.hi),(cc.OR,cc.lo,cc.hi)],['기존 4곳','신규 210곳','합산 214곳'],1,BLUE,'정중함 1표준편차당 오즈비')
    wr=w[(w.scenario=='primary_7d')&(w.method=='individual')].set_index('estimand')
    interval(bx,[tuple(wr.loc[n,['estimate_pp','lower_95_pp','upper_95_pp']]) for n in ('equal_project','equal_issue')],['프로젝트 기준','이슈 기준'],0,ORANGE,'정중함 점수 0.10당 응답률 차이 (%p)')
    fig.text(.04,.055,'점은 추정값, 가로선은 95% 신뢰구간이다. 신규 210곳의 구간은 저장소 단위 군집오차를 반영했다.',color=GRAY,size=10)
    fig.savefig(plots/'response_association.png',dpi=180);plt.close(fig)
    f,aa=plt.subplots(1,2,figsize=(11.8,4.7))
    f.subplots_adjust(left=.10,right=.97,top=.71,bottom=.22,wspace=.44)
    title(f,'프로젝트 안에서 관찰한 차이','신규 프로젝트별로 계산했다. 각 프로젝트에 같은 비중을 주며 표집 가중치는 적용하지 않았다.')
    diff=freq.q4_minus_q1_7d_pp.dropna();ax,bx=aa
    ax.hist(diff,bins=np.arange(-102.5,103,5),color=BLUE,alpha=.85,edgecolor='white',lw=.55)
    ax.axvline(0,c=INK,lw=1,ls='--');ax.set_xlabel('정중함 상위 25% − 하위 25%의 7일 응답률 (%p)')
    ax.set_ylabel('프로젝트 수');ax.set_title(f'사분위 응답률 차이 · {len(diff)}곳',loc='left',fontsize=12)
    factors=[('strat_tfidf_mean','정중함'),('uses_template','템플릿 사용'),('log_words','글 길이'),('has_code','코드 첨부'),('is_contributor','기여 이력')]
    for i,(k,label) in enumerate(factors):
        vals=cor[cor['var']==k].rho.dropna();q=vals.quantile([.25,.5,.75]);y=len(factors)-i-1
        if len(vals):bx.plot([q.loc[.25],q.loc[.75]],[y,y],lw=4,c=BLUE if i==0 else '#8ea3b2',solid_capstyle='round');bx.plot(q.loc[.5],y,'o',ms=6,c=INK)
    bx.axvline(0,c=INK,lw=1,ls='--');bx.set_yticks(range(len(factors)),[v[1] for v in factors][::-1]);bx.tick_params(axis='y',length=0)
    bx.set_title('7일 응답과의 스피어만 상관',loc='left',fontsize=12);bx.set_xlabel('프로젝트별 상관계수의 중앙값과 사분위 범위')
    f.text(.04,.055,'프로젝트에 따라 이슈 수와 추정 오차가 다르다. 개별 프로젝트의 분모와 신뢰구간은 결과표에서 확인할 수 있다.',size=10,color=GRAY)
    f.savefig(plots/'within_project_patterns.png',dpi=180);plt.close(f)
    f,(ax,bx)=plt.subplots(1,2,figsize=(11.8,4.65))
    f.subplots_adjust(left=.13,right=.97,top=.69,bottom=.22,wspace=.55)
    title(f,'측정 방식과 본문 시점을 바꾼 결과','왼쪽은 신규 210곳의 통제 모형, 오른쪽은 게시 당시 본문을 복원한 동일 이슈의 프로젝트 기준 가중 추정이다.')
    al=adj[(adj.cohort=='novel_projects')&(adj['sample']=='base')&(adj.model=='full')&(adj.outcome=='resp_7d')].set_index('term')
    keys=['strat_tfidf_mean','tfidf_reg_mean','tfidf_cls_mean','strat_cls_mean']
    interval(ax,[tuple(al.loc[k,['OR','lo','hi']]) for k in keys],['전략+단어 (B2)','단어 회귀','단어 분류','전략 분류'],1,BLUE,'각 지표 1표준편차당 오즈비')
    paired=w[(w.estimand=='equal_project')&(w.method=='individual')].set_index('scenario')
    interval(bx,[tuple(paired.loc[k,['estimate_pp','lower_95_pp','upper_95_pp']]) for k in ['paired_current_7d','paired_opening_7d']],['현재 본문','게시 당시 본문'],0,ORANGE,'정중함 점수 0.10당 응답률 차이 (%p)')
    f.text(.04,.055,'복원 표본은 전체 자료의 일부다. 회귀 오즈비는 원 연구 방식의 구간, 가중 응답률 차이는 표집 설계 기반 구간을 표시했다.',size=10,color=GRAY)
    f.savefig(plots/'measurement_sensitivity.png',dpi=180);plt.close(f)
if __name__=='__main__':make()
