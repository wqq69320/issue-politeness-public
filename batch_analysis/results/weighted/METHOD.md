# 가중 추정치 읽기

`estimates.csv`는 같은 프로젝트 안에서 B2 점수가 0.10 높을 때의 응답률 차이를 퍼센트포인트로 표시한다. `scenario=primary_7d`, `method=individual`이 주 추정치다. 저장소와 이슈 특성을 보정했다.

`equal_issue`는 개별 이슈를, `equal_project`는 각 저장소를 같은 비중으로 보는 기준이다. 분산 계산에는 프로젝트가 발견된 시간 구간, 프로젝트 선별 확률, 저장소 안 이슈의 비복원 추출을 반영한다. 계산식은 `../../weighted.py`, 결합포함확률은 `project_probabilities.json.gz`에 있다.

`speed.csv`의 값은 답변을 받은 이슈에 한해 첫 응답 시간에 1분을 더한 값의 기하평균 비율이다. 1보다 작으면 답변까지 걸린 시간이 더 짧다는 뜻이다.
