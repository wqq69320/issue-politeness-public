# GitHub 이슈의 정중함과 응답

같은 프로젝트 안에서 더 정중하게 쓴 이슈는 답변을 더 자주, 더 빨리 받을까? 2025년 1월 1일부터 2026년 10월 27일까지 올라온 영어 이슈를 살펴봤다. 답변은 작성자 본인과 봇을 제외한 사람이 남긴 첫 댓글로 셌다.

주 분석에는 신규 프로젝트 210곳에서 최대 100건씩 뽑은 이슈 18,501건을 썼다. 글의 정중함 점수가 1표준편차 높을 때 7일 내 응답 오즈는 1.052배였다(95% 신뢰구간 1.02~1.09). 답변이 달린 이슈에서 첫 답변까지 걸린 시간은 뚜렷한 차이가 없었다. 이 비교만으로 말투를 바꾸면 답변이 늘어난다고 말하기는 어렵다.

[주 분석 결과표](unified/results/sampled100/odds_ratios.csv) · [응답 시간](unified/results/sampled100/speed.csv) · [사분위별 응답률 그림](unified/results/figs/fig8_quartile_cohorts.png)

## 다시 돌려보기

저장된 정중함 점수를 사용하므로 GitHub 인증 없이 실행할 수 있다. Python 3.12 환경에서 저장소 루트를 기준으로 실행한다. 아래 명령은 `unified/results/`에 결과를 다시 쓴다. 패키지 버전에 따라 회귀값 끝자리가 조금 달라질 수 있다.

```sh
python -m pip install numpy pandas scipy statsmodels threadpoolctl matplotlib koreanize-matplotlib
python unified/unified.py
python unified/sampled.py
python unified/viz_unified.py
```

처음 조사한 4곳의 자료는 `data/`에 있다. 추가로 수집한 57곳은 `expansion/`, 확률표본 156곳은 `probability_cohort/`에 있다. 표본 사이에 겹치는 곳이 있어 신규 프로젝트 수는 210곳이다. 프로젝트마다 최대 100건을 쓰는 주 분석과 별도로, 표집 가중치를 적용한 결과는 [가중 분석 표](batch_analysis/results/weighted/estimates.csv)에 담았다.

정중함 모델의 학습 자료는 [Stanford Politeness Corpus](data/corpus/Readme.txt)다.