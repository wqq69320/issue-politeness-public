# 기존 4곳의 분석 그림
import warnings

import koreanize_matplotlib  # noqa: F401
import matplotlib as mpl
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm

warnings.filterwarnings("ignore")
C_LO, C_HI = "#2a78d6", "#eb6834"
L_LO, L_HI = "정중함 하위 25%", "정중함 상위 25%"
INK, INK2, MUTED, GRID, BASE = "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7"
REPOS = ["deno", "go", "ollama", "open-webui"]
mpl.rcParams.update({
    "figure.facecolor": "white", "axes.facecolor": "white", "savefig.facecolor": "white",
    "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
    "axes.edgecolor": BASE, "axes.grid": True, "axes.grid.axis": "y", "grid.color": GRID, "grid.linewidth": 0.8,
    "axes.axisbelow": True, "xtick.color": INK2, "ytick.color": INK2, "axes.labelcolor": INK2,
    "text.color": INK, "font.size": 11, "axes.titlesize": 13, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "legend.frameon": False, "savefig.dpi": 300, "savefig.bbox": "tight", "axes.unicode_minus": False,
})


def load():
    d = pd.read_csv("data/issues_prepared.csv", low_memory=False).merge(pd.read_csv("data/scores_methods.csv"), on=["repo", "number"])
    b = d[(d.excluded == 0) & (d.dup == 0) & (d.n_sent > 0)].copy()
    b["polite"] = b["strat_tfidf_mean"]
    b["polite_q"] = b.groupby("repo_short")["polite"].transform(lambda x: pd.qcut(x, 4, labels=[1, 2, 3, 4])).astype(int)
    return b


def bar_pair(ax, x, v_lo, v_hi, n_lo=None, n_hi=None, width=0.38, fmt="{:.0%}"):
    b1 = ax.bar(x - width / 2, v_lo, width, color=C_LO, label=L_LO, zorder=3)
    b2 = ax.bar(x + width / 2, v_hi, width, color=C_HI, label=L_HI, zorder=3)
    for bars, vals, ns in [(b1, v_lo, n_lo), (b2, v_hi, n_hi)]:
        for i, (bb, v) in enumerate(zip(bars, vals)):
            lab = fmt.format(v)
            if ns is not None:
                lab += f"\n(n={int(ns[i]):,})"
            ax.text(bb.get_x() + bb.get_width() / 2, v + 0.012, lab, ha="center", va="bottom", fontsize=8, color=INK2, linespacing=1.1)


def pct(ax):
    ax.yaxis.set_major_formatter(mpl.ticker.PercentFormatter(1.0, decimals=0)); ax.tick_params(length=0)


def fig_simple(b):
    fig, ax = plt.subplots(figsize=(9, 4.2))
    cols = ["#9ec5f4", "#6da7ec", "#f3a583", "#eb6834"]
    x = np.arange(4); w = 0.2
    t = b.groupby(["repo_short", "polite_q"])["resp_7d"].mean().unstack().reindex(REPOS)
    for qi in range(4):
        bars = ax.bar(x + (qi - 1.5) * w, t[qi + 1], w, color=cols[qi], label=f"Q{qi+1}" + (" (가장 덜 정중)" if qi == 0 else " (가장 정중)" if qi == 3 else ""), zorder=3)
        for bb, v in zip(bars, t[qi + 1]):
            ax.text(bb.get_x() + bb.get_width() / 2, v + 0.012, f"{v:.0%}", ha="center", fontsize=7.5, color=INK2)
    ax.set_xticks(x, REPOS); ax.set_ylim(0, 1.12); pct(ax)
    ax.set_ylabel("7일 응답률"); ax.legend(fontsize=8.5, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=4, title="정중함 점수 사분위(레포 안)", title_fontsize=8.5)
    ax.set_title("단순 비교: 정중함 사분위에 따른 7일 응답률 — 레포마다 방향이 다르고 차이는 작다", pad=38)
    fig.savefig("results/figs/fig0_simple_comparison.png"); plt.close(fig)


def fig_hidden_relation(b):
    fig, axes = plt.subplots(1, 4, figsize=(15, 4.4), sharey=True, gridspec_kw={"wspace": 0.08})
    for ax, r in zip(axes, REPOS):
        g = b[(b.repo_short == r) & b.polite_q.isin([1, 4])]
        strat = "self_structured" if r == "deno" else "uses_template"
        labels = ["구조화 안 함", "자체 구조화"] if r == "deno" else ["템플릿 미사용", "템플릿 사용"]
        tab = g.groupby([strat, "polite_q"])["resp_7d"].agg(["mean", "size"]).unstack("polite_q")
        x = np.arange(2)
        bar_pair(ax, x, tab["mean"][1].values, tab["mean"][4].values, tab["size"][1].values, tab["size"][4].values)
        ax.set_xticks(x, labels); ax.set_title(r, pad=8); ax.set_ylim(0, 1.12); pct(ax)
    axes[0].set_ylabel("7일 안에 사람의 첫 댓글을 받은 비율"); axes[0].legend(loc="upper left", fontsize=9)
    fig.suptitle("같은 층(템플릿 사용 여부) 안에서 비교하면 정중함에 따른 응답률 차이는 작다", x=0.01, ha="left", fontsize=13, fontweight="bold", y=1.02)
    fig.savefig("results/figs/fig1_response_by_template_and_politeness.png"); plt.close(fig)


def fig_polite_template(b):
    fig, axes = plt.subplots(1, 2, figsize=(11, 4), gridspec_kw={"wspace": 0.25})
    x = np.arange(4)
    lo, hi = [], []
    for r in REPOS:
        g = b[b.repo_short == r]; col = "self_structured" if r == "deno" else "uses_template"
        t = g.groupby("polite_q")[col].mean(); lo.append(t[1]); hi.append(t[4])
    ax = axes[0]; bar_pair(ax, x, lo, hi)
    ax.set_xticks(x, ["deno\n(자체 구조화율)", "go", "ollama", "open-webui"]); ax.set_ylim(0, 1.05); pct(ax)
    ax.set_title("① 정중한 이슈는 템플릿을 덜 쓴다 (ollama·open-webui)"); ax.set_ylabel("템플릿 사용률"); ax.legend(fontsize=9, loc="upper left")
    ax = axes[1]; r_no, r_yes = [], []
    for r in REPOS:
        g = b[b.repo_short == r]; col = "self_structured" if r == "deno" else "uses_template"
        t = g.groupby(col)["resp_7d"].mean(); r_no.append(t[0]); r_yes.append(t[1])
    w = 0.38
    ax.bar(x - w / 2, r_no, w, color="#9ec5f4", label="템플릿 미사용", zorder=3); ax.bar(x + w / 2, r_yes, w, color="#1c5cab", label="템플릿 사용", zorder=3)
    for xi, (a, c) in enumerate(zip(r_no, r_yes)):
        ax.text(xi - w / 2, a + 0.012, f"{a:.0%}", ha="center", fontsize=8.5, color=INK2); ax.text(xi + w / 2, c + 0.012, f"{c:.0%}", ha="center", fontsize=8.5, color=INK2)
    ax.set_xticks(x, ["deno\n(자체 구조화)", "go", "ollama", "open-webui"]); ax.set_ylim(0, 1.05); pct(ax)
    ax.set_title("② 템플릿을 쓴 이슈가 응답을 더 받는다 (deno는 반대)"); ax.set_ylabel("7일 응답률"); ax.legend(fontsize=9, loc="upper left")
    fig.savefig("results/figs/fig2_politeness_vs_template.png"); plt.close(fig)


def fig_forest():
    orr = pd.read_csv("results/or_by_repo.csv"); pooled = pd.read_csv("results/pooled.csv")
    models = ["단순", "+템플릿", "+모든 통제"]; pm = {"단순": "+레포", "+템플릿": "+레포+템플릿", "+모든 통제": "+레포+모든 통제"}
    colors = {"단순": "#9ec5f4", "+템플릿": "#5598e7", "+모든 통제": "#104281"}
    fig, axes = plt.subplots(1, 2, figsize=(12, 5.2), sharey=True, gridspec_kw={"wspace": 0.06})
    for ax, (measure, title) in zip(axes, [("B2 전략+TF-IDF", "주 지표: 전략 21개 + TF-IDF 점수, 1 표준편차 증가당"), ("A' TF-IDF 회귀", "보조 지표: TF-IDF 회귀 점수, 1 표준편차 증가당")]):
        groups = REPOS + ["통합(레포 통제)"]; yt, yl = [], []
        for gi, gname in enumerate(groups):
            base_y = -(gi * 4)
            for mi, m in enumerate(models):
                if gname == "통합(레포 통제)":
                    q = pooled[(pooled["sample"] == "기본") & (pooled.measure == measure) & (pooled.outcome == "resp_7d") & (pooled.model == pm[m])].iloc[0]
                else:
                    q = orr[(orr.repo == gname) & (orr.measure == measure) & (orr.outcome == "resp_7d") & (orr.model == m)].iloc[0]
                y = base_y - mi * 0.9
                ax.plot([q.lo, q.hi], [y, y], color=colors[m], lw=2, solid_capstyle="round", zorder=3)
                ax.plot(q.OR, y, "o", color=colors[m], ms=7, zorder=4, markeredgecolor="white", markeredgewidth=1)
                if m == "+모든 통제":
                    ax.text(max(q.hi, 1.0) * 1.05, y, f"{q.OR:.2f} [{q.lo:.2f}, {q.hi:.2f}]", va="center", fontsize=8.5, color=INK2)
            yt.append(base_y - 0.9); yl.append(gname if gname != "통합(레포 통제)" else "통합\n(레포 통제)")
            if gi < len(groups) - 1:
                ax.axhline(base_y - 3.2, color=GRID, lw=0.8, zorder=1)
        ax.axvline(1, color=BASE, lw=1.2, zorder=2); ax.set_xscale("log")
        ax.set_xticks([0.7, 0.8, 0.9, 1, 1.1, 1.25, 1.4]); ax.set_xticklabels(["0.7", "0.8", "0.9", "1", "1.1", "1.25", "1.4"])
        ax.xaxis.set_minor_formatter(mpl.ticker.NullFormatter()); ax.set_xlim(0.68, 1.75)
        ax.set_yticks(yt, yl); ax.tick_params(axis="y", length=0); ax.grid(axis="y", visible=False); ax.grid(axis="x", visible=True)
        ax.set_title(title, fontsize=11.5); ax.set_xlabel("7일 내 응답 오즈비 (1보다 크면 정중할수록 응답을 더 받음)")
    handles = [mpl.lines.Line2D([], [], color=c, marker="o", lw=2, label=m) for m, c in colors.items()]
    axes[0].legend(handles=handles, loc="lower left", fontsize=9, title="통제 변수", title_fontsize=9)
    fig.suptitle("템플릿·구조 변수를 통제하면 오즈비가 1에 모인다 — 통합 0.997 (go만 양(+), open-webui만 음(-))", x=0.01, ha="left", fontsize=13, fontweight="bold", y=0.99)
    fig.savefig("results/figs/fig3_forest_odds_ratios.png"); plt.close(fig)


def fig_heatmap():
    c = pd.read_csv("results/spearman_by_repo.csv")
    names = {"polite": "정중함 점수 (B2, 주 지표)", "tfidf_reg_mean": "정중함 점수 (A' 회귀)", "strat_cls_mean": "정중함 점수 (B 전략만)", "vader_compound": "VADER 감성",
             "uses_template": "템플릿 사용", "self_structured": "자체 구조화(제목 사용)", "kind_bug": "버그 이슈", "log_words": "글 길이(log)", "has_code": "코드 블록",
             "has_log": "로그 첨부", "env_filled": "환경 정보 칸 수", "n_images": "이미지 수", "n_links": "링크 수", "is_contributor": "작성자 CONTRIBUTOR", "weekend": "주말 작성"}
    order = list(names)
    fig, axes = plt.subplots(1, 2, figsize=(11, 6), gridspec_kw={"wspace": 0.08})
    cmap = LinearSegmentedColormap.from_list("div", ["#1c5cab", "#6da7ec", "#f0efec", "#ec9a9a", "#b32e2e"])
    for ax, (out, title) in zip(axes, [("resp_7d", "7일 내 응답 여부와의 상관"), ("log_hours(응답받은 이슈)", "응답 시간(log)과의 상관 — 응답받은 이슈만")]):
        m = c[c.outcome == out].pivot(index="var", columns="repo", values="rho").reindex(order)[REPOS]
        p = c[c.outcome == out].pivot(index="var", columns="repo", values="p").reindex(order)[REPOS]
        im = ax.imshow(m.values, cmap=cmap, norm=TwoSlopeNorm(0, -0.35, 0.35), aspect="auto")
        for i in range(m.shape[0]):
            for j in range(m.shape[1]):
                v = m.values[i, j]
                if np.isnan(v):
                    continue
                ax.text(j, i, f"{v:+.2f}{'*' if p.values[i, j] < 0.05 else ''}", ha="center", va="center", fontsize=8.5, color="white" if abs(v) > 0.2 else INK)
        ax.set_xticks(range(4), REPOS); ax.set_yticks(range(len(order)), [names[v] for v in order] if ax is axes[0] else [""] * len(order))
        ax.tick_params(length=0); ax.grid(False)
        for s in ax.spines.values():
            s.set_visible(False)
        ax.set_title(title, fontsize=11); ax.axhline(3.5, color="white", lw=3)
    cb = fig.colorbar(im, ax=axes, fraction=0.025, pad=0.02); cb.set_label("스피어만 ρ   (* p<0.05)", color=INK2); cb.outline.set_visible(False)
    fig.suptitle("정중함 점수(위 4행)는 상관이 약하고, 구조·정보 변수(아래)가 응답을 설명한다", x=0.01, ha="left", fontsize=13, fontweight="bold", y=0.98)
    fig.savefig("results/figs/fig4_spearman_heatmap.png"); plt.close(fig)


def fig_hours(b):
    g = b[(b.responded == 1) & b.polite_q.isin([1, 4])]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4), gridspec_kw={"wspace": 0.25})
    ax = axes[0]; bins = np.linspace(0, 168, 57)
    for k, col, lab in [(1, C_LO, L_LO), (4, C_HI, L_HI)]:
        ax.hist(g.first_any_hours[g.polite_q == k].clip(upper=168), bins=bins, density=True, histtype="step", lw=2, color=col, label=lab)
    ax.set_xlabel("첫 응답까지 시간 (시간 단위, 7일에서 자름)"); ax.set_ylabel("밀도"); ax.tick_params(length=0)
    ax.set_title(f"변환 전: 오른쪽으로 길게 치우침 (왜도 {b[b.responded==1].first_any_hours.skew():.1f})"); ax.legend(fontsize=9)
    ax = axes[1]; bins = np.linspace(-2, 4, 49)
    for k, col, lab in [(1, C_LO, L_LO), (4, C_HI, L_HI)]:
        ax.hist(g.log_hours[g.polite_q == k], bins=bins, density=True, histtype="step", lw=2, color=col, label=lab)
    ax.set_xticks([-2, -1, 0, 1, 2, 3, 4], ["0.6분", "6분", "1시간", "10시간", "4일", "6주", "1년"])
    ax.set_xlabel("첫 응답까지 시간 (log10)"); ax.set_title(f"log10 변환 후: 좌우 대칭에 가까움 (왜도 {b[b.responded==1].log_hours.skew():.2f})")
    m1, m4 = g.first_any_hours[g.polite_q == 1].median(), g.first_any_hours[g.polite_q == 4].median()
    ax.text(0.98, 0.95, f"중앙값  하위 25% {m1:.1f}시간 / 상위 25% {m4:.1f}시간", transform=ax.transAxes, ha="right", va="top", fontsize=9, color=INK2); ax.tick_params(length=0)
    fig.suptitle("응답 속도(응답받은 이슈만): 두 분포가 겹친다 — 정중함과 응답 속도는 무관", x=0.01, ha="left", fontsize=13, fontweight="bold", y=1.0)
    fig.savefig("results/figs/fig5_response_time_log_transform.png"); plt.close(fig)


def fig_validity(b):
    val = pd.read_csv("results/method_validity.csv")
    names = {"strat_tfidf": "전략 21개\n+ TF-IDF\n(채택)", "tfidf_reg": "TF-IDF\n회귀", "tfidf_cls": "TF-IDF\n분류", "transformer": "트랜스포머\n(polite-guard)", "strat_cls": "전략 21개만"}
    val = val.set_index("method").reindex(list(names)).reset_index()
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.3), gridspec_kw={"wspace": 0.3, "width_ratios": [1.15, 1]})
    ax = axes[0]; x = np.arange(len(val))
    cols = ["#104281"] + ["#86b6ef"] * (len(val) - 1)
    bars = ax.bar(x, val.spearman_all, color=cols, width=0.62, zorder=3)
    for bb, v, a in zip(bars, val.spearman_all, val.quartile_acc):
        ax.text(bb.get_x() + bb.get_width() / 2, v + 0.008, f"ρ={v:.2f}\n정확도 {a:.0%}", ha="center", va="bottom", fontsize=8.5, color=INK2, linespacing=1.2)
    ax.set_xticks(x, [names[m] for m in val.method], fontsize=9); ax.set_ylim(0, 0.6); ax.tick_params(length=0)
    ax.set_ylabel("사람이 매긴 정중함 점수와의 스피어만 ρ"); ax.set_title("방법별 검증: Stanford 코퍼스 10,956건, 학습에 안 쓴 폴드")
    ax = axes[1]
    t = b.groupby("polite_q")["strat_tfidf_mean"].agg(["mean", "size"])
    rule_free = b.groupby("polite_q")["resp_7d"].mean()
    ax.axis("off")
    txt = ("채택한 점수(B2)의 작동 방식\n"
           "• 문장을 spaCy로 구문 분석 → 논문(Danescu-Niculescu-Mizil 외, 2013)의\n   정중함 전략 21개 유무(감사·사과·가정법 완곡·직접 명령 등)\n"
           "• 같은 문장의 단어 1~2그램 TF-IDF를 이어 붙임\n"
           "• 사람 5명이 점수를 매긴 요청문 상위 25%(정중) / 하위 25%(무례)\n   5,480건으로 로지스틱 회귀 학습 → 문장별 P(정중) 0~1\n"
           "• 이슈의 사람 글 문장들 점수를 평균 → 이슈 정중함 점수\n\n"
           f"이슈 데이터(n={len(b):,}): 평균 {b.strat_tfidf_mean.mean():.3f}, 표준편차 {b.strat_tfidf_mean.std():.3f}\n"
           f"사분위 평균 점수: " + " / ".join(f"Q{q} {v:.2f}" for q, v in t["mean"].items()) + "\n"
           f"글 길이와의 상관 ρ={b[['strat_tfidf_mean','log_words']].corr('spearman').iloc[0,1]:+.2f} (길이 효과 없음)")
    ax.text(0, 0.98, txt, va="top", ha="left", fontsize=9.3, color=INK, linespacing=1.5)
    fig.suptitle("측정 타당성: 후보 5종을 사람 점수로 검증해 가장 일치하는 방식을 채택", x=0.01, ha="left", fontsize=13, fontweight="bold", y=1.02)
    fig.savefig("results/figs/fig6_measurement_validity.png"); plt.close(fig)


if __name__ == "__main__":
    import os
    b = load()
    for f in ["fig6_rule_vs_ml_agreement.png"]:
        p = os.path.join("results/figs", f)
        if os.path.exists(p):
            os.remove(p)
    fig_simple(b); fig_hidden_relation(b); fig_polite_template(b); fig_forest(); fig_heatmap(); fig_hours(b); fig_validity(b)
    print("저장: results/figs/")
