확장 표본 분석

두 번의 수집에 모두 등장한 이슈는 한 번만 셌다. features.csv.gz에는 이슈별 정중함 점수와 통제 변수가 있고, responses.csv.gz에는 수집 시점까지 확인한 첫 응답이 있다. repo_id와 number로 연결한다. 이슈와 양식 원본은 ../expansion/result/와 ../probability_cohort/prob/에서 읽는다.

저장소별 응답률과 오즈비는 results/classic/project_summary.csv에, 확률표본의 가중 추정치는 results/weighted/에 있다. 프로젝트당 최대 100건을 쓴 주 분석은 ../unified/에 있다.

이 폴더에서 python replay.py를 실행하면 저장된 점수로 분석을 다시 돌린다. 공개용 본문을 다시 채점하려면 --rescore를 붙인다. 사용한 라이브러리 버전은 environment.txt에 있다.
