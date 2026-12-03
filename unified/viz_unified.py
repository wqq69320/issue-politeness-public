# 통합 분석 그림 저장 위치는 unified/results/figs/
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
import matplotlib as mpl
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm
from viz import INK2, GRID, BASE, C_LO, C_HI, pct

R = ROOT / 'unified' / 'results'; F = R / 'figs'; F.mkdir(parents=True, exist_ok=True)
COH = ['기존 4곳', '확률표본 155곳', '신규 210곳', '전체 214곳']
N = {'기존 4곳': '19,412건', '확률표본 155곳': '13,153건', '신규 210곳': '22,935건', '전체 214곳': '42,347건'}
S = R / 'sampled100'
NS = {'기존 4곳': '400건', '확률표본 155곳': '13,039건', '신규 210곳': '18,501건', '전체 214곳': '18,901건'}
MAIN = ['신규 210곳', '확률표본 155곳']                                   # 주 분석에서 기존 4곳 제외
LAB = {'신규 210곳': '210곳 전체', '확률표본 155곳': '그중 확률표본 155곳'}


def fig_forest(src=R, n=N, coh=COH, lab=None, out='fig7b_forest_cohorts_alldata.png', title='모든 이슈 사용: 기존 4곳은 관계 없음(0.997), 새 레포들은 작은 양(+)의 관계(1.05~1.07)', xlim=(0.9, 1.2), ticks=(0.9, 0.95, 1, 1.05, 1.1, 1.15)):
    o = pd.read_csv(src/'odds_ratios.csv')
    stages = ['단순', '+템플릿', '+모든 통제']
    colors = {'단순': '#9ec5f4', '+템플릿': '#5598e7', '+모든 통제': '#104281'}
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.6), sharey=True, gridspec_kw={'wspace': 0.06, 'width_ratios': [1.25, 1]})
    for ax, (measure, sub, sts) in zip(axes, [('B2', '주 지표: 전략 21개 + TF-IDF, 1 표준편차 증가당', stages),
                                               ("A' 회귀", "보조 지표: TF-IDF 회귀 점수 (모든 통제)", ['+모든 통제'])]):
        yt, yl = [], []
        lab = lab or {}
        for gi, c in enumerate(coh):
            base = -gi * 4
            for mi, st in enumerate(sts):
                q = o[(o.cohort == c) & (o.measure == measure) & (o.outcome == 'resp_7d') & (o.stage == st)].iloc[0]
                y = base - (mi * 0.9 if len(sts) > 1 else 0.9)
                ax.plot([q.lo, q.hi], [y, y], color=colors[st], lw=2, solid_capstyle='round', zorder=3)
                ax.plot(q.OR, y, 'o', color=colors[st], ms=7, zorder=4, markeredgecolor='white', markeredgewidth=1)
                if st == '+모든 통제':
                    star = ' *' if q.p < 0.05 else ''
                    ax.text(q.hi * 1.01, y, f'{q.OR:.3f} [{q.lo:.2f}, {q.hi:.2f}]{star}', va='center', fontsize=8.5, color=INK2)
            yt.append(base - 0.9); yl.append(f'{lab.get(c, c)}\n({n[c]})')
            if gi < len(coh) - 1: ax.axhline(base - 3.0, color=GRID, lw=0.8, zorder=1)
        ax.axvline(1, color=BASE, lw=1.2, zorder=2); ax.set_xscale('log')
        ax.set_xticks(list(ticks)); ax.set_xticklabels([f'{v:g}' for v in ticks])
        ax.xaxis.set_minor_formatter(mpl.ticker.NullFormatter()); ax.set_xlim(*xlim)
        ax.set_yticks(yt, yl); ax.tick_params(axis='y', length=0); ax.grid(axis='y', visible=False); ax.grid(axis='x', visible=True)
        ax.set_title(sub, fontsize=11.5); ax.set_xlabel('7일 내 응답 오즈비 (1보다 크면 정중할수록 응답을 더 받음)')
    axes[0].legend(handles=[mpl.lines.Line2D([], [], color=c, marker='o', lw=2, label=m) for m, c in colors.items()],
                   loc='lower right' if len(coh) >= 4 else 'upper right', fontsize=9, title='통제 변수', title_fontsize=9)
    fig.suptitle(title, x=0.01, ha='left', fontsize=13, fontweight='bold', y=1.0)
    fig.text(0.01, -0.03, '* p<0.05. 레포 고정효과 로지스틱 회귀, 통제 12개(템플릿·종류·글 길이·코드·로그·환경 정보·이미지·링크·자체 구조화·CONTRIBUTOR·주말·작성 월).', fontsize=8.5, color=INK2)
    fig.savefig(F/out); plt.close(fig)


def fig_quartile(src=S, n=NS, coh=MAIN, lab=LAB, out='fig8_quartile_cohorts.png'):
    q = pd.read_csv(src/'quartile_rates.csv')
    cols = ['#9ec5f4', '#6da7ec', '#f3a583', C_HI]; cols[0] = '#9ec5f4'; cols[1] = C_LO
    cols = ['#2a78d6', '#86b6ee', '#f3a583', '#eb6834']
    fig, ax = plt.subplots(figsize=(7.5, 4.2)); x = np.arange(len(coh)); w = 0.2
    for k in range(1, 5):
        v = [q[(q.cohort == c) & (q.q == k)].resp_7d.iloc[0] for c in coh]
        bars = ax.bar(x + (k - 2.5) * w, v, w, color=cols[k - 1], label=f'Q{k}' + (' (가장 덜 정중)' if k == 1 else ' (가장 정중)' if k == 4 else ''), zorder=3)
        for b, vv in zip(bars, v): ax.text(b.get_x() + b.get_width() / 2, vv + 0.01, f'{vv:.0%}', ha='center', fontsize=8, color=INK2)
    ax.set_xticks(x, [f'{lab.get(c, c)}\n({n[c]})' for c in coh]); ax.set_ylim(0, 0.7); pct(ax)
    ax.set_ylabel('7일 안 응답률'); ax.legend(ncol=4, loc='upper right', fontsize=9, title='레포 안 정중함 사분위', title_fontsize=9)
    ax.set_title('정중함 사분위별 7일 응답률 (210곳, 레포마다 최대 100건)')
    fig.savefig(F/out); plt.close(fig)


def fig_heatmap():
    c = pd.read_csv(R/'within_repo_spearman.csv')
    order = ['정중함 점수(B2)', '템플릿 사용', '자체 구조화', '환경 정보 칸 수', '로그 첨부', '코드 블록', '이미지 수', '링크 수', '버그 이슈', '글 길이(log)', '작성자 CONTRIBUTOR', '주말 작성']
    fig, axes = plt.subplots(1, 2, figsize=(11, 5.4), gridspec_kw={'wspace': 0.05})
    cmap = LinearSegmentedColormap.from_list('d', ['#2a78d6', '#ffffff', '#eb6834']); norm = TwoSlopeNorm(0, -0.2, 0.2)
    for ax, (col, t) in zip(axes, [('rho_resp', '7일 안 응답 여부'), ('rho_speed', '응답 시간(응답받은 이슈, log)')]):
        m = c.pivot(index='var', columns='cohort', values=col).reindex(index=order, columns=COH)
        ax.imshow(m.values, cmap=cmap, norm=norm, aspect='auto')
        for i in range(m.shape[0]):
            for j in range(m.shape[1]):
                ax.text(j, i, f'{m.values[i, j]:+.2f}', ha='center', va='center', fontsize=8.5, color='#0b0b0b')
        ax.set_xticks(range(len(COH)), [k.replace(' ', '\n') for k in COH], fontsize=9); ax.grid(False)
        ax.set_yticks(range(len(order)), order if ax is axes[0] else []); ax.tick_params(length=0); ax.set_title(t, fontsize=11.5)
        ax.axhline(0.5, color=INK2, lw=1)
    fig.suptitle('레포 안 순위상관(스피어만): 정중함은 |ρ|≤0.04, 응답과 더 관련 있는 것은 정보량·작성자', x=0.01, ha='left', fontsize=13, fontweight='bold')
    fig.savefig(F/'fig9_heatmap_cohorts.png'); plt.close(fig)


if __name__ == '__main__':
    fig_forest()
    fig_forest(S, NS, MAIN, LAB, 'fig7_forest_cohorts.png', '신규 210곳(레포마다 최대 100건): 정중할수록 7일 안 응답을 조금 더 받는다', (0.95, 1.25), (0.95, 1, 1.05, 1.1, 1.15, 1.2))
    fig_quartile(); fig_heatmap()
