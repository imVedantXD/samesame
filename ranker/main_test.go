// Tests of the ranking rules themselves. tests/test_parity.py (Python) checks that this
// program and samesame/rank.py give the same answers on a whole catalogue; the tests here
// check that those answers are the right ones, one rule at a time.
//
//	go test ./...            from this folder
//	go test -bench . ./...   with the micro-benchmark
package main

import (
	"math"
	"math/rand"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"testing"
)

func hours(x float64) *float64 { return &x }

// A refundable, instantly confirmed offer from a reliable supplier; tests change one thing.
func offer(id string, price float64, change func(*Offer)) Offer {
	o := Offer{ID: id, Supplier: id, PriceUSD: price, CancelH: hours(24), Available: true, Reliability: 0.97}
	if change != nil {
		change(&o)
	}
	return o
}

func ids(rows []Ranked) []string {
	out := []string{}
	for i := range rows {
		out = append(out, rows[i].ID)
	}
	return out
}

func TestRoundIsPythonRound(t *testing.T) {
	cases := []struct {
		x      float64
		places int
		want   float64
	}{
		{2.675, 2, 2.67}, // stored as 2.67499999..., so it goes down, as in Python
		{1.005, 2, 1.0},
		{0.125, 2, 0.12}, // an exact tie goes to the even digit
		{0.375, 2, 0.38},
		{2.5, 0, 2},
		{3.5, 0, 4},
		{107.1, 2, 107.1},
		{0.123456789, 6, 0.123457},
	}
	for _, c := range cases {
		if got := round(c.x, c.places); got != c.want {
			t.Errorf("round(%v, %d) = %v, want %v", c.x, c.places, got, c.want)
		}
	}
}

func TestMoney(t *testing.T) {
	cases := map[float64]string{0: "0.00", 5: "5.00", 100: "100.00", 1000: "1,000.00", 1234.5: "1,234.50",
		1234567.891: "1,234,567.89", -1234.5: "-1,234.50"}
	for x, want := range cases {
		if got := money(x); got != want {
			t.Errorf("money(%v) = %q, want %q", x, got, want)
		}
	}
}

func TestTermsAreReadForTheSearchDate(t *testing.T) {
	cases := []struct {
		name string
		o    Offer
		days float64
		want Terms
	}{
		{"free cancellation until two days before, booked two weeks ahead",
			offer("A", 100, func(o *Offer) { o.CancelH = hours(48) }), 14,
			Terms{Price: 100, Flex: 1, Window: 288, Rel: 0.97, Avail: 1}},
		{"the same offer one day ahead: the deadline has passed",
			offer("A", 100, func(o *Offer) { o.CancelH = hours(48) }), 1,
			Terms{Price: 100, Rel: 0.97, Avail: 1}},
		{"exactly at the deadline counts as passed",
			offer("A", 100, func(o *Offer) { o.CancelH = hours(48) }), 2,
			Terms{Price: 100, Rel: 0.97, Avail: 1}},
		{"non-refundable",
			offer("A", 100, func(o *Offer) { o.CancelH = nil }), 14,
			Terms{Price: 100, Rel: 0.97, Avail: 1}},
		{"pay later is worth nothing without free cancellation",
			offer("A", 100, func(o *Offer) { o.CancelH, o.PayLater = nil, true }), 14,
			Terms{Price: 100, Rel: 0.97, Avail: 1}},
		{"pay later with free cancellation",
			offer("A", 100, func(o *Offer) { o.PayLater = true }), 14,
			Terms{Price: 100, Flex: 1, Window: 312, PayLater: 1, Rel: 0.97, Avail: 1}},
		{"on request",
			offer("A", 100, func(o *Offer) { o.Available = false }), 14,
			Terms{Price: 100, Flex: 1, Window: 312, Rel: 0.97}},
	}
	for _, c := range cases {
		if got := termsOf(&c.o, c.days); got != c.want {
			t.Errorf("%s: got %+v, want %+v", c.name, got, c.want)
		}
	}
}

func TestDominates(t *testing.T) {
	base := Terms{Price: 100, Flex: 1, Window: 312, Rel: 0.97, Avail: 1}
	with := func(change func(*Terms)) Terms {
		x := base
		change(&x)
		return x
	}
	cases := []struct {
		name string
		a, b Terms
		want bool
	}{
		{"an offer never beats itself", base, base, false},
		{"cheaper on equal terms", with(func(x *Terms) { x.Price = 95 }), base, true},
		{"dearer on equal terms", base, with(func(x *Terms) { x.Price = 95 }), false},
		{"same price, longer window", with(func(x *Terms) { x.Window = 324 }), base, true},
		{"cheaper but non-refundable is a trade-off, not a win",
			with(func(x *Terms) { x.Price, x.Flex, x.Window = 90, 0, 0 }), base, false},
		{"cheaper with a shorter window is a trade-off too",
			with(func(x *Terms) { x.Price, x.Window = 95, 300 }), base, false},
		{"cheaper but prepaid, against pay later",
			with(func(x *Terms) { x.Price = 95 }), with(func(x *Terms) { x.PayLater = 1 }), false},
		{"a hair less reliable still wins on price",
			with(func(x *Terms) { x.Price, x.Rel = 95, 0.965 }), base, true},
		{"clearly less reliable does not",
			with(func(x *Terms) { x.Price, x.Rel = 95, 0.90 }), base, false},
		{"a hair more reliable is not a reason by itself",
			with(func(x *Terms) { x.Rel = 0.975 }), base, false},
		{"cheaper but on request", with(func(x *Terms) { x.Price, x.Avail = 95, 0 }), base, false},
	}
	for _, c := range cases {
		if got := dominates(&c.a, &c.b); got != c.want {
			t.Errorf("%s: got %v, want %v", c.name, got, c.want)
		}
	}
}

// The story of step 4 of the guided tour: one offer leads, one costs a little more and adds
// something, one is dropped because the leader is cheaper on equal terms.
func TestRankOffersGivesEveryPositionAReason(t *testing.T) {
	offers := []Offer{
		offer("D", 105, nil),
		offer("F", 102, func(o *Offer) { o.CancelH = hours(12) }),
		offer("B", 100, nil),
	}
	shown, dominated := rankOffers(offers, 14, "balanced")
	if got := ids(shown); !reflect.DeepEqual(got, []string{"B", "F"}) {
		t.Fatalf("shown %v, want [B F]", got)
	}
	if got := ids(dominated); !reflect.DeepEqual(got, []string{"D"}) {
		t.Fatalf("dominated %v, want [D]", got)
	}
	b, f, d := shown[0], shown[1], dominated[0]
	if *b.Rank != 1 || b.Reason != "lowest price, free cancellation" || b.PriceToWin != nil {
		t.Errorf("leader: rank %d, reason %q, price to win %v", *b.Rank, b.Reason, b.PriceToWin)
	}
	// balanced profile: no pay later costs 2%, reliability 0.97 costs 3%
	if b.Effective != 105.0 || f.Effective != 107.1 {
		t.Errorf("effective prices %v and %v, want 105 and 107.1", b.Effective, f.Effective)
	}
	if *f.Rank != 2 || f.Reason != "longer free cancellation for $2.00 more" || *f.PriceToWin != 100.0 {
		t.Errorf("second: rank %d, reason %q, price to win %v", *f.Rank, f.Reason, *f.PriceToWin)
	}
	if d.Rank != nil || *d.DominatedBy != "B" || *d.PriceToWin != 100.0 ||
		d.Reason != "dominated by B: $5.00 cheaper with equal or better terms" {
		t.Errorf("dominated: rank %v, by %q, reason %q, price to win %v", d.Rank, *d.DominatedBy, d.Reason, *d.PriceToWin)
	}
}

func TestRankOffersDoesNotDependOnInputOrder(t *testing.T) {
	rng := rand.New(rand.NewSource(7))
	offers := make([]Offer, 40)
	for i := range offers {
		offers[i] = offer(string(rune('A'+i%26))+string(rune('a'+i/26)), float64(90+rng.Intn(12)), func(o *Offer) {
			o.Reliability = 0.90 + float64(rng.Intn(10))/100
			o.PayLater, o.Available = rng.Intn(2) == 0, rng.Intn(5) > 0
			if rng.Intn(3) == 0 {
				o.CancelH = nil
			} else {
				o.CancelH = hours(float64(12 * (1 + rng.Intn(6))))
			}
		})
	}
	wantShown, wantDominated := rankOffers(offers, 14, "balanced")
	if len(wantShown) == 0 || len(wantDominated) == 0 {
		t.Fatalf("the example should have offers of both kinds, got %d shown and %d dominated", len(wantShown), len(wantDominated))
	}
	for round := 0; round < 25; round++ {
		rng.Shuffle(len(offers), func(i, j int) { offers[i], offers[j] = offers[j], offers[i] })
		shown, dominated := rankOffers(offers, 14, "balanced")
		if !reflect.DeepEqual(ids(shown), ids(wantShown)) || !reflect.DeepEqual(ids(dominated), ids(wantDominated)) {
			t.Fatalf("shuffle %d changed the ranking", round)
		}
	}
	for i := range wantShown { // nothing shown is beaten by anything
		for j := range offers {
			a, b := termsOf(&offers[j], 14), wantShown[i].Terms
			if dominates(&a, &b) {
				t.Errorf("%s is shown although %s beats it on every term", wantShown[i].ID, offers[j].ID)
			}
		}
	}
}

func TestBuyerProfileChangesTheLeader(t *testing.T) {
	offers := []Offer{
		offer("cheap", 100, func(o *Offer) { o.CancelH, o.Reliability = nil, 1 }),
		offer("flexible", 110, func(o *Offer) { o.Reliability = 1 }),
	}
	for profile, want := range map[string]string{"price_first": "cheap", "flexible": "flexible"} {
		shown, dominated := rankOffers(offers, 14, profile)
		if len(dominated) != 0 || len(shown) != 2 || shown[0].ID != want {
			t.Errorf("%s: leader %v with %d dominated, want %s and none", profile, ids(shown), len(dominated), want)
		}
	}
}

func TestACardDoesNotLeadWithAnOptionStillInReview(t *testing.T) {
	p := &Product{ID: "P1", Variants: []Variant{
		{ID: "v-open", Status: "unverified", Offers: []Offer{offer("A", 50, nil)}},
		{ID: "v-sure", Status: "verified", Offers: []Offer{offer("B", 80, nil)}},
		{ID: "v-empty", Status: "verified"},
	}}
	if _, lead := rankProduct(p, 14, "balanced"); lead == nil || lead.ID != "v-sure" {
		t.Errorf("lead %+v, want the verified variant although the other is cheaper", lead)
	}
	p.Variants = p.Variants[:1]
	if _, lead := rankProduct(p, 14, "balanced"); lead == nil || lead.ID != "v-open" {
		t.Errorf("lead %+v, want the only variant there is", lead)
	}
	p.Variants[0].Offers = nil
	if _, lead := rankProduct(p, 14, "balanced"); lead != nil {
		t.Errorf("lead %+v, want none: there is nothing to sell", lead)
	}
}

func TestACardLeadsWithItsCheapestOption(t *testing.T) {
	p := &Product{ID: "P1", Variants: []Variant{
		{ID: "v-b", Status: "verified", Offers: []Offer{offer("A", 80, nil)}},
		{ID: "v-c", Status: "verified", Offers: []Offer{offer("B", 70, nil)}},
		{ID: "v-a", Status: "verified", Offers: []Offer{offer("C", 70, nil)}},
	}}
	// 70 twice: the tie goes to the lower id, so the answer does not depend on the order
	if _, lead := rankProduct(p, 14, "balanced"); lead == nil || lead.ID != "v-a" {
		t.Errorf("lead %+v, want v-a", lead)
	}
	p.Variants[2].Offers[0].PriceUSD = 75
	if _, lead := rankProduct(p, 14, "balanced"); lead == nil || lead.ID != "v-c" {
		t.Errorf("lead %+v, want v-c, the cheapest", lead)
	}
}

func TestCardScoreIsTheWeightedSumOfItsFiveBars(t *testing.T) {
	p := &Product{ID: "P1", Name: "Burj Khalifa At The Top", Suppliers: 3, Fill: 0.75, Variants: []Variant{
		{ID: "v1", Status: "verified", Offers: []Offer{offer("A", 90, nil), offer("B", 100, nil), offer("C", 110, nil)}},
	}}
	for profile, w := range cardWeights {
		card := makeCard(p, 14, profile)
		if len(card.Why) != len(cardOrder) {
			t.Fatalf("%s: %d bars, want %d", profile, len(card.Why), len(cardOrder))
		}
		sum, total := 0.0, 0.0
		for _, k := range cardOrder {
			if card.Why[k] < 0 || card.Why[k] > 1 {
				t.Errorf("%s: bar %s is %v, outside 0..1", profile, k, card.Why[k])
			}
			sum += w[k] * card.Why[k]
			total += w[k]
		}
		if math.Abs(total-1) > 1e-9 {
			t.Errorf("%s: the weights add up to %v, not 1", profile, total)
		}
		if math.Abs(card.Score-sum) > 1e-4 {
			t.Errorf("%s: score %v, bars add up to %v", profile, card.Score, sum)
		}
	}
	card := makeCard(p, 14, "balanced")
	// 3 of 4 suppliers; leader 10% under the median of 100, half of the 20% that fills the bar
	want := map[string]float64{"coverage": 0.75, "price": 0.5, "flex": 1, "reliability": 0.8, "content": 0.75}
	if !reflect.DeepEqual(card.Why, want) {
		t.Errorf("bars %v, want %v", card.Why, want)
	}
	if card.Lead.Supplier != "A" || card.Lead.Dominated != 2 || card.Offers != 3 || card.Lead.Highest != 110 {
		t.Errorf("lead %+v, offers %d", card.Lead, card.Offers)
	}
}

func TestSearchMatchesEveryWordByPrefix(t *testing.T) {
	one := []Variant{{ID: "v", Status: "verified", Offers: []Offer{offer("A", 100, nil)}}}
	two := []Variant{{ID: "v", Status: "verified", Offers: []Offer{offer("A", 40, nil)}}}
	products := []*Product{
		{ID: "P1", Name: "Burj Khalifa At The Top", Words: []string{"burj", "khalifa", "at", "the", "top"}, Suppliers: 4, Variants: one},
		{ID: "P2", Name: "Dubai Frame", Words: []string{"dubai", "frame"}, Suppliers: 1, Variants: two},
		{ID: "P3", Name: "Nothing To Sell", Words: []string{"nothing"}},
	}
	cases := []struct {
		q    string
		want []string
	}{
		{"", []string{"P1", "P2"}}, // a product without offers has no card
		{"bur kha", []string{"P1"}},
		{"BURJ!!", []string{"P1"}},
		{"frame", []string{"P2"}},
		{"burj frame", []string{}},
		{"xyz", []string{}},
	}
	for _, c := range cases {
		total, cards := search(products, c.q, 14, "balanced", "recommended", 50)
		got := []string{}
		for _, card := range cards {
			got = append(got, card.ID)
		}
		if total != len(c.want) || !reflect.DeepEqual(got, c.want) {
			t.Errorf("search %q: %v (total %d), want %v", c.q, got, total, c.want)
		}
	}
	if _, cards := search(products, "", 14, "balanced", "price", 50); cards[0].ID != "P2" {
		t.Errorf("sorted by price, the first card is %s, want the cheaper P2", cards[0].ID)
	}
	if total, cards := search(products, "", 14, "balanced", "recommended", 1); total != 2 || len(cards) != 1 {
		t.Errorf("limit 1: %d cards of %d, want 1 of 2", len(cards), total)
	}
}

func TestLoadIndexesEveryOption(t *testing.T) {
	path := filepath.Join(t.TempDir(), "catalog.json")
	snapshot := `{"version": 3, "reliability": {"A": 0.97},
	 "products": [{"id": "P1", "vertical": "hotel", "city": "Dubai", "name": "Atlantis The Palm", "words": ["atlantis"],
	   "variants": [{"id": "v1", "status": "verified", "offers": [{"id": "o1", "supplier": "A", "price_usd": 100}]},
	                {"id": "v2", "status": "verified", "offers": [{"id": "o2", "supplier": "B", "price_usd": 120}]}]},
	  {"id": "P2", "vertical": "sightseeing", "city": "Dubai", "name": "Dubai Frame", "variants": []}]}`
	if err := os.WriteFile(path, []byte(snapshot), 0o600); err != nil {
		t.Fatal(err)
	}
	s, err := load(path)
	if err != nil {
		t.Fatal(err)
	}
	if s.Version != 3 || len(s.byID) != 2 || len(s.byPlace["hotel|Dubai"]) != 1 || len(s.byPlace["sightseeing|Dubai"]) != 1 {
		t.Errorf("version %d, %d ids, places %v", s.Version, len(s.byID), s.byPlace)
	}
	if at, ok := s.byOption["B|o2"]; !ok || at != [2]int{0, 1} {
		t.Errorf("option B|o2 is at %v (found: %v), want product 0, variant 1", at, ok)
	}
	if _, err := load(filepath.Join(t.TempDir(), "missing.json")); err == nil {
		t.Error("a missing snapshot must be an error")
	}
	if err := os.WriteFile(path, []byte(`{"products": [`), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := load(path); err == nil {
		t.Error("a cut-off snapshot must be an error, so that the old one keeps serving")
	}
}

func TestRequestParameters(t *testing.T) {
	cases := []struct {
		query   string
		days    float64
		profile string
		ok      bool
	}{
		{"", 14, "balanced", true},
		{"days=30&profile=flexible", 30, "flexible", true},
		{"days=0", 0, "balanced", true},
		{"days=-1", 0, "", false},
		{"days=731", 0, "", false},
		{"days=soon", 0, "", false},
		{"days=NaN", 0, "", false},
		{"profile=cheapest", 0, "", false},
	}
	for _, c := range cases {
		days, profile, err := params(httptest.NewRequest("GET", "/search?"+c.query, nil))
		if (err == nil) != c.ok || days != c.days || profile != c.profile {
			t.Errorf("%q: days %v, profile %q, error %v; want %v, %q, ok=%v", c.query, days, profile, err, c.days, c.profile, c.ok)
		}
	}
}

func BenchmarkRankFiftyOffers(b *testing.B) {
	rng := rand.New(rand.NewSource(1))
	offers := make([]Offer, 50)
	for i := range offers {
		offers[i] = offer(string(rune('A'+i%26))+string(rune('a'+i/26)), float64(80+rng.Intn(40)), func(o *Offer) {
			o.Reliability = 0.90 + float64(rng.Intn(10))/100
			o.CancelH = hours(float64(12 * (1 + rng.Intn(6))))
		})
	}
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		rankOffers(offers, 14, "balanced")
	}
}
