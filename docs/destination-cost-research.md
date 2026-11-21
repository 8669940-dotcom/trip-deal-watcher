# 여행지별 경비 조사

조사일은 2026년 11월 21일(KST)입니다. 성인 3명이 시내 숙소 한 객실을 이용하고, 택시는 가능한 경우 차량 한 대를 공유하는 조건입니다. 이 문서의 공개 요금은 예산을 세울 때 사용할 근거입니다. 항공권과 숙소의 실제 재고, 예약일별 요금과 결제 총액은 결제 화면에서 확인합니다.

## 비용 조회와 계산

공항 코드와 현지 일수를 정하면 기존 설정에 저장된 추정치를 조회할 수 있습니다. 아래 명령은 예약 서비스에 접속하지 않고 로컬 설정을 읽습니다.

```powershell
.\.venv\Scripts\python.exe -m trip_deal_watcher costs DAD --days 4
```

공통 설정과 도시별 비용 범위는 [config/trip.yaml](../config/trip.yaml)에 있습니다. 항공편을 대조할 때 현지 도착일부터 현지 출발일까지 포함해 식비와 시내 이동 일수를 계산합니다. 숙소는 별도로 체크인일부터 체크아웃일까지의 박수로 조회합니다.

식비와 시내 교통은 각각 1인 1일 범위에 성인 수와 현지 일수를 곱합니다. 목적지 공항과 시내 사이의 왕복 교통비는 3인 전체 기준으로 한 번 더합니다. 간단한 현지 식당과 대중교통을 주로 이용하는 경우를 하단으로, 식사 선택 폭과 차량 이동을 늘리는 경우를 상단으로 잡았습니다. 음식이나 차량을 실제로 구매하는 시점의 요금과 환율은 달라질 수 있습니다.

| 목적지 | 식비 1인/일 | 시내 교통 1인/일 | 공항 왕복 3인 | 현지 4일 3인 소계 |
| --- | ---: | ---: | ---: | ---: |
| DAD 다낭 | 15,000~30,000원 | 1,000~4,000원 | 7,000~15,000원 | 199,000~423,000원 |
| CXR 나트랑 | 21,000~42,000원 | 2,000~5,000원 | 18,000~48,000원 | 294,000~612,000원 |
| TAO 칭다오 | 17,000~32,000원 | 2,500~6,000원 | 9,000~95,000원 | 243,000~551,000원 |
| PVG 상하이 | 18,000~34,000원 | 3,000~7,000원 | 9,000~74,000원 | 261,000~566,000원 |
| NGO 나고야 | 28,000~50,000원 | 5,000~8,500원 | 50,000~73,000원 | 446,000~775,000원 |

표의 소계는 식비와 현지 교통비입니다. 여행 전체 예산에는 여기에 성인 3인 왕복 항공권, 필요한 수하물, 세금과 필수 요금을 포함한 전 일정 숙소 금액, 한국 내 공항 이동 등 해당 일행의 추가 지출을 반영합니다. 선택 관광은 이용할 경우 더합니다.

원화 예산은 현찰 환전과 결제 변동 여유를 감안해 **100 VND = 6원**, **1 CNY = 205원**, **1 JPY = 8.5원**, USD 표시 참고가는 **1 USD = 1,350원**을 사용했습니다. 11월 20일 기준으로 한국자금중개의 베트남 100동 고시는 5.17원, IBK기업은행 위안화 매매기준율은 200.46원, 엔화 100엔 매매기준율은 839.58원이었습니다. [한국자금중개 고시](https://www.kmbco.com/kor/rate/financial_rate.do), [IBK 위안화 고시](https://global.ibk.co.kr/en/services/ExchangeRate/CNY?dt=2026.11.20), [IBK 엔화 고시](https://global.ibk.co.kr/vi/services/ExchangeRate/JPY?dt=2026.11.20)

## DAD 다낭

- **식비.** Sita의 공개 메뉴에서 아침 국수 49,000~79,000 VND, 볶음밥과 면류 129,000~169,000 VND, 커피 30,000~50,000 VND를 확인했습니다. 이를 바탕으로 간단한 식사, 메인 요리와 음료를 조합한 1인 하루 250,000~500,000 VND를 잡았습니다. [Sita 메뉴](https://www.sitadanang.com/en/menu)
- **교통.** 공항 T2를 경유하는 12번 버스는 시 관광청 안내 기준 05:30~19:00에 운행하고, 보조 노선 편도 요금은 8,000 VND입니다. Grab 4인승 기준은 첫 2km 22,000 VND, 추가 1km당 11,000 VND, 분당 400 VND입니다. 공항은 시내행 차량을 3명이 공유하는 경우로 잡았으며, 야간과 차량 수요에 따라 값이 달라집니다. 현지 투어와 호이안 왕복은 표의 시내 교통 범위에 포함하지 않았습니다. [다낭공항 이동 안내](https://danangfantasticity.com/en/travel-information/guide-for-visitors-arriving-at-and-departing-from-da-nang-international-airport), [다낭 시내버스 안내](https://danangfantasticity.com/cn/nhung-dieu-can-biet/xe-buyt-da-nang-2026-tong-hop-tuyen-lo-trinh-gia-ve-va-cach-di-chuyen), [Grab 요금표](https://www.grab.com/vn/en/transport/car/)
- **숙박.** Green Hotel은 싱글 침대 3개인 트리플의 공개 1박 가격으로 스탠더드 730,000 VND, 디럭스 1,000,000 VND를 표시합니다. 원화 약 43,800~60,000원/객실·박입니다. Quoc Cuong Center의 트리플 공개가는 1,500,000 VND/객실·박입니다. 여행일 판매 여부와 세금 포함 전 일정 총액은 별도 조회가 필요합니다. [Green Hotel 객실 및 요금](https://greenhoteldn.com.vn/en/), [Quoc Cuong Center 트리플](https://quoccuongcenterhotel.com.vn/en/rooms/triple-room/)
- **선택 일정.** 바나힐 일반 성인권은 1,000,000 VND로 케이블카 왕복을 포함해 3인 약 180,000원입니다. 호이안 구시가지 외국인 입장권은 120,000 VND/인으로 3인 약 21,600원입니다. 관광지까지의 이동비를 따로 더합니다. 다낭의 9~12월 우기는 계절 특성이므로 여행일 날씨는 출발 전에 다시 확인합니다. [바나힐 운영사 요금](https://sunworld.vn/vi/banahills/cam-nang-du-lich/bang-gia-ve-va-dich-vu-tai-sun-world-ba-na-hills-nam-2026-19796), [다낭시 관광지 요금](https://danangfantasticity.com/en/plan-your-da-nang-journey-2026-updated-admission-prices-for-attractions-and-tourist-sites), [다낭 계절 안내](https://danangfantasticity.com/en/weather-da-nang)

## CXR 나트랑

- **식비.** InterContinental Nha Trang 공개 메뉴의 쌀국수는 190,000 VND, 볶음밥은 180,000~220,000 VND이며 서비스료 5%와 현지 세금이 별도입니다. 하루 350,000~700,000 VND는 일부 끼니를 간단한 현지 식사로 구성한다는 추정치입니다. 고급 해산물과 주류의 추가 비용을 감안합니다. [InterContinental 메뉴](https://nhatrang.intercontinental.com/wp-content/uploads/sites/100/2026/01/Ala-Carte-Menu.pdf)
- **교통.** 깜라인 국제공항에서 시내까지 18번 버스는 안내 기준 편도 50,000 VND/인, 50~60분입니다. 3인 왕복 300,000 VND에 해당하는 18,000원을 하단으로 잡았습니다. 공항의 차량당 편도 고시가는 4인승 300,000 VND, 7인승 360,000 VND, GSM 350,000~400,000 VND입니다. 상단은 차량 한 대를 이용해 편도 400,000 VND씩 지출하는 경우입니다. 시내 이동은 Green SM이 공개한 15,500~20,000 VND/km를 참고했습니다. 공항버스 이용 가능 시간과 택시 짐 적재는 별도로 확인합니다. [깜라인 공항 교통](https://www.camranh.aero/en/airport-guide/transport/parking), [카인호아성 18번 버스](https://dulichso.khanhhoa.gov.vn/article/tuyen-18-san-bay-cam-ranh-trung-tam-nha-trang-xe-buyt-dat-moi-b9c), [Green SM 요금 참고](https://www.greensm.com/vn-vi/news/taxi-nha-trang)
- **숙박.** Ruby Luxury의 Executive Triple 정원은 성인 3명이고 객실 페이지 표시가는 USD 60부터입니다. 원화 약 81,000원의 시작가로 참고하며 12월 숙박의 박당 확정가와 세금은 예약 화면에서 확인합니다. Vesna의 Premier Triple은 성인 3명, 싱글 침대 3개 객실로 요금 확인용 대안입니다. [Ruby Luxury 객실](https://rubyluxurynhatrang.com/accommodation), [Vesna 트리플](https://www.vesnahotelnhatrang.com/rooms/premier-triple/)
- **선택 일정.** 빈원더스 일반 성인권은 VAT와 케이블카 왕복을 포함해 1,050,000 VND/인, 3인 약 189,000원입니다. 관광청은 9~12월을 우기로 안내하며, 외교부는 11월 11일 카인호아성 집중호우와 침수·산사태 주의를 공지했습니다. 12월 항공권을 결제하기 전에 여행일 예보와 도로, 선박 운영을 확인합니다. [빈원더스 공식 요금](https://vinwonders.com/en/vinwonders-nha-trang-price-and-regulations/?lang=en), [베트남 관광청 기후 안내](https://vietnam.travel/things-to-do/weather-and-climate-vietnam/), [외교부 안전 공지](https://0404.go.kr/bbs/safetyNtc/1339335/detail2?ntnCd=86)

## TAO 칭다오

- **식비.** 칭다오시가 2026년 9월에 소개한 해산물 판촉 메뉴 가격은 2인 168 CNY, 4인 278 CNY였습니다. 당시 외식 가격 사례로 삼아 간단한 끼니와 한 번의 일반 식당 식사를 섞는 1인 하루 약 83~156 CNY를 예산에 반영했습니다. 해당 판촉가의 12월 적용 여부는 확인되지 않았습니다. [칭다오시 식당 사례](https://www.qingdao.gov.cn/ywdt/bmdt/202609/t20260929_10744456.shtml)
- **교통.** 자오둥 공항 지하철 편도 7 CNY 기준 3인 왕복은 42 CNY, 차량 한 대의 편도 170~230 CNY 기준 택시 왕복은 340~460 CNY입니다. 그 양 끝을 원화로 반올림해 공항 왕복 범위로 잡았습니다. 시내 지하철은 2 CNY부터입니다. [칭다오 교통 안내](https://www.inqingdao.com/en/transportation), [중국국제항공 공항 안내](https://webresource.airchina.com.cn/en-US/content/travel_info/preparing/conditions/destination/china/tao/)
- **숙박과 선택 일정.** greet Qingdao Shandong Road의 패밀리 객실은 킹 침대와 싱글 침대를 갖춘 3인 예약 확인용 예시입니다. 12월 판매 여부와 세금 포함 요금은 체크인·체크아웃 날짜를 입력해 확인합니다. 칭다오 맥주박물관 기본 입장료는 60 CNY부터이며, 같은 요금을 적용하면 3인 약 36,900원입니다. [Accor 객실](https://all.accor.com/hotel/C808/index.en.shtml), [칭다오 맥주박물관 안내](https://www.inqingdao.com/en/explore/attractions/tsingtao-beer-museum)

## PVG 상하이

- **식비.** 상하이시 음식 안내에 나온 성젠바오 4개 11 CNY와 일반 식당의 1인 평균 92 CNY를 참고했습니다. 현지 간편식과 식당을 조합해 1인 하루 약 88~166 CNY로 추정했습니다. [성젠바오 가격 사례](https://english.shanghai.gov.cn/en-GlobalTasteinShanghai2026-LocalFlavors/20260430/c012ba9f05414f3184be86244a03e950.html), [식당 가격 사례](https://english.shanghai.gov.cn/en-GlobalTasteinShanghai2026-LocalFlavors/20260410/1554e7ea15da4a6796e5bf8dc5cfb57f.html)
- **교통.** 상하이시 안내의 푸둥공항 지하철 2호선은 편도 약 7 CNY/인, 인민광장행 택시는 약 180 CNY/차량입니다. 이에 따라 3인 왕복 지하철 42 CNY와 차량 왕복 360 CNY를 환산했습니다. 시내 지하철은 3 CNY부터입니다. 야간 운임과 실제 숙소 위치에 따른 변경분을 확인합니다. [상하이시 공항 이동](https://english.shanghai.gov.cn/en-Individuals-Transportation-PublicTransport/20260813/7366238930024ac8b22e5adf82217bd8.html), [상하이시 시내 교통](https://english.shanghai.gov.cn/en-Transportation/20240102/44f499a17b324b25996f2d58fcbf5f23.html)
- **숙박.** Novotel Living Shanghai Jingan의 퀸 침대와 싱글 침대가 있는 3인 객실은 재고 확인용 예시입니다. 호텔 페이지에서 여행일과 성인 3명을 입력해 객실이 판매되는지와 전체 숙박비를 확인합니다. [Accor 객실](https://all.accor.com/hotel/C3E7/index.en.shtml)

## NGO 나고야

- **식비.** 나고야 관광 안내의 세금 포함 사례는 라멘 920엔, 기시멘 1,180~1,300엔, 히쓰마부시 3,100~4,950엔입니다. 간단한 식사 위주부터 장어 요리를 포함하는 경우까지 고려해 1인 하루 28,000~50,000원을 잡았습니다. [나고야 관광 식사 사례](https://db.nagoya-info.jp/feature/detail/130/)
- **교통.** 주부 공항과 메이테쓰 나고야역을 잇는 철도는 ANA 안내 기준 1인 편도 일반 980엔, 뮤스카이 이용 시 1,430엔입니다. 3인 왕복 5,880~8,580엔을 원화로 환산했습니다. 시내는 지하철 24시간권 760엔, 주말 및 매월 8일 버스·지하철권 620엔, 일반 버스·지하철 1일권 870엔을 참고했습니다. [ANA 공항 이동](https://www.ana.co.jp/en/us/travel-information/airport-and-city-info/nagoya/), [나고야시 교통국 이용 안내](https://www.kotsu.city.nagoya.jp/rp/Jassets/pdf/lang/city_bus_subway_guide_2026.pdf)
- **숙박.** Hotel Keihan Nagoya의 Standard Triple은 성인 3명까지 투숙할 수 있고 엑스트라 베드를 사용합니다. 예약일별 판매 여부와 세금 포함 전 일정 요금을 확인합니다. [Hotel Keihan 객실 안내](https://nagoya.hotelkeihan.co.jp/rooms/standard-triple-room/)
- **입국 및 출국 비용.** 일본 외무성은 한국 일반여권 소지자를 단기 체재 비자 면제 대상으로 안내합니다. 일본 국제관광여객세 3,000엔/인은 항공사가 징수합니다. 주부 공항 제1터미널 국제선 출발의 여객시설료 3,000엔과 보안료 580엔도 발권 시 납부합니다. 항공권 세금 포함 총액에 해당 항목이 들어 있는지 확인하고 반영 시 중복을 피합니다. [일본 외무성 비자 면제](https://www.mofa.go.jp/j_info/visit/visa/short/novisa.html), [일본 국세청 관광세](https://www.nta.go.jp/english/taxes/indirect/basic_knowledge.htm), [주부 공항 시설료](https://www.centrair.jp/en/flight/pfc/202611index.html)

## 입국비 기준과 도시 추가 방법

베트남 조사 결과에는 한국 일반여권 소지자가 해당 단기 관광 무사증 조건을 충족하는 경우 비자비 0원을 적용했습니다. 현행 대상은 최대 45일이며 2028년 3월 14일까지입니다. 다낭 입국 사전신고는 총영사관 공지 기준 출발 72시간 전부터 작성할 수 있으며, 실제 여행 전 이용 공항별 시행 여부를 확인합니다. [주한 베트남대사관 무사증 안내](https://vnembassy-seoul.mofa.gov.vn/vi/web/guest/tin-chi-tiet/chi-tiet/viet-nam-39-s-visa-exemption-list-57163-596.html), [주다낭총영사관 공지](https://hochiminh.mofa.go.kr/vn-hochiminh-ko/brd/m_27024/view.do?seq=1339307), [베트남 이민국 신고 사이트](https://prearrival.immigration.gov.vn/)

중국 조사 결과도 한국 일반여권 소지자가 2026년 12월 31일까지 단기 관광 30일 이내 무사증 조건을 충족하는 경우 비자비 0원을 적용했습니다. 중국 국가이민관리국은 외국인 온라인 입국신고에 수수료가 없다고 안내합니다. [주한중국대사관 무사증 안내](https://kr.china-embassy.gov.cn/kor/lsfw/lszj/202511/t20251106_11748002.htm), [중국 국가이민관리국 입국신고 안내](https://en.nia.gov.cn/n147418/n147463/c191530/content.html)

새 도시는 현지 공개 메뉴, 교통 운영사 또는 공항의 요금, 객실 정원과 예약일별 총액, 공식 입국 안내 순으로 조사합니다. 출처, 확인일, 원화 환산 기준을 함께 기록하고 [config/trip.yaml](../config/trip.yaml)의 목적지 항목에 식비, 시내 교통비, 공항 왕복 단체비를 저장합니다. 공항 요금이 1인당이면 성인 수를 곱하고, 차량당이면 필요한 차량 수만큼 반영합니다. 숙소 정원과 세금 포함 전 일정 요금이 확인되면 항공권과 합산해 총예산을 판단합니다.
