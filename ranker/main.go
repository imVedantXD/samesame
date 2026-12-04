// SameSame online ranker.
//
// The online path of the architecture: Search -> Live offers -> Lookup -> Rank -> Respond.
// It holds the catalogue snapshot in memory (which supplier option belongs to which variant of
// which product) and turns a set of offers into an explained listing page.
//
// Standard library only. The rules are the same as samesame/rank.py and samesame/listing.py;
// tests/test_parity.py runs both on the same input and compares the output.
//
//	ranker -snapshot data/catalog.json -addr 127.0.0.1:8090     serve
//	ranker -snapshot data/catalog.json -bench 2000              measure latency and exit
package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"log"
	"math"
	"net/http"
	"os"
	"sort"
	"strconv"
	"strings"
	"sync/atomic"
	"time"
)

type Offer struct {
	ID          string   `json:"id"`
	Supplier    string   `json:"supplier"`
	PriceUSD    float64  `json:"price_usd"`
	CancelH     *float64 `json:"cancel_h"`
	PayLater    bool     `json:"pay_later"`
	Available   bool     `json:"available"`
	Reliability float64  `json:"reliability"`
}

type Variant struct {
	ID     string  `json:"id"`
	Label  string  `json:"label"`
	Status string  `json:"status"`
	Offers []Offer `json:"offers"`
}

type Product struct {
	ID        string    `json:"id"`
	Vertical  string    `json:"vertical"`
	City      string    `json:"city"`
	Name      string    `json:"name"`
	Category  string    `json:"category"`
	Star      *float64  `json:"star"`
	Fill      float64   `json:"fill"`
	Suppliers int       `json:"suppliers"`
	Words     []string  `json:"words"`
	Variants  []Variant `json:"variants"`
}

type Snapshot struct {
	Version     int64              `json:"version"`
	Products    []Product          `json:"products"`
	Reliability map[string]float64 `json:"reliability"`
	byPlace     map[string][]*Product
	byID        map[string]*Product
	byOption    map[string][2]int // "supplier|offer id" -> product index, variant index
}

type Terms struct {
	Price    float64 `json:"price"`
	Flex     int     `json:"flex"`
	Window   float64 `json:"window"`
	PayLater int     `json:"pay_later"`
	Rel      float64 `json:"rel"`
	Avail    int     `json:"avail"`
}

type Ranked struct {
	Offer
	Rank        *int     `json:"rank,omitempty"`
	Terms       Terms    `json:"terms"`
	Effective   float64  `json:"effective_price"`
	Reason      string   `json:"reason"`
	PriceToWin  *float64 `json:"price_to_win"`
	DominatedBy *string  `json:"dominated_by,omitempty"`
	eff         float64
	key         float64 // eff rounded once, for ordering
}

type RankedVariant struct {
	ID        string   `json:"id"`
	Label     string   `json:"label"`
	Status    string   `json:"status"`
	Shown     []Ranked `json:"shown"`
	Dominated []Ranked `json:"dominated"`
}

type Lead struct {
	VariantID string  `json:"variant_id"`
	Label     string  `json:"label"`
	Status    string  `json:"status"`
	Supplier  string  `json:"supplier"`
	OfferID   string  `json:"offer_id"`
	PriceUSD  float64 `json:"price_usd"`
	Effective float64 `json:"effective_price"`
	Flex      int     `json:"flex"`
	PayLater  int     `json:"pay_later"`
	Reason    string  `json:"reason"`
	Offers    int     `json:"offers"`
	Dominated int     `json:"dominated"`
	Highest   float64 `json:"highest_price"`
}

type Card struct {
	ID         string             `json:"id"`
	Name       string             `json:"name"`
	Vertical   string             `json:"vertical"`
	City       string             `json:"city"`
	Category   string             `json:"category"`
	Star       *float64           `json:"star"`
	Suppliers  int                `json:"suppliers"`
	Variants   int                `json:"variants"`
	Offers     int                `json:"offers"`
	Unverified int                `json:"unverified"`
	Lead       Lead               `json:"lead"`
	Score      float64            `json:"score"`
	Why        map[string]float64 `json:"why"`
}

type weights struct{ flex, payLater, reliability, onRequest float64 }

// Penalty, as a share of the price, for lacking each term (samesame/rank.py PROFILES).
var profiles = map[string]weights{
	"price_first": {0.02, 0.00, 1.0, 0.05},
	"balanced":    {0.08, 0.02, 1.0, 0.10},
	"flexible":    {0.20, 0.05, 1.0, 0.10},
}

// Share of the card score given to each component (samesame/listing.py WEIGHTS).
var cardWeights = map[string]map[string]float64{
	"balanced":    {"coverage": 0.35, "price": 0.25, "flex": 0.15, "reliability": 0.15, "content": 0.10},
	"price_first": {"coverage": 0.30, "price": 0.40, "flex": 0.05, "reliability": 0.15, "content": 0.10},
	"flexible":    {"coverage": 0.25, "price": 0.15, "flex": 0.35, "reliability": 0.15, "content": 0.10},
}
var cardOrder = []string{"coverage", "price", "flex", "reliability", "content"}

const relEps = 0.01

func round(x float64, places int) float64 {
	// Python's round(): correctly rounded, ties to even, on the decimal value.
	v, _ := strconv.ParseFloat(strconv.FormatFloat(x, 'f', places, 64), 64)
	return v
}

func money(x float64) string {
	s := strconv.FormatFloat(x, 'f', 2, 64)
	neg := strings.HasPrefix(s, "-")
	if neg {
		s = s[1:]
	}
	whole, frac := s[:len(s)-3], s[len(s)-3:]
	var b strings.Builder
	for i, c := range whole {
		if i > 0 && (len(whole)-i)%3 == 0 {
			b.WriteByte(',')
		}
		b.WriteRune(c)
	}
	if neg {
		return "-" + b.String() + frac
	}
	return b.String() + frac
}

func termsOf(o *Offer, days float64) Terms {
	window := 0.0
	if o.CancelH != nil {
		window = days*24.0 - *o.CancelH
	}
	t := Terms{Price: o.PriceUSD, Rel: o.Reliability}
	if window > 0 {
		t.Flex, t.Window = 1, window
	}
	if o.PayLater && t.Flex == 1 {
		t.PayLater = 1
	}
	if o.Available {
		t.Avail = 1
	}
	return t
}

func dominates(a, b *Terms) bool {
	noWorse := a.Price <= b.Price && a.Flex >= b.Flex && a.Window >= b.Window && a.PayLater >= b.PayLater &&
		a.Rel >= b.Rel-relEps && a.Avail >= b.Avail
	better := a.Price < b.Price || a.Flex > b.Flex || a.Window > b.Window || a.PayLater > b.PayLater ||
		a.Rel > b.Rel+relEps || a.Avail > b.Avail
	return noWorse && better
}

func penalty(t *Terms, w weights) float64 {
	return w.flex*float64(1-t.Flex) + w.payLater*float64(1-t.PayLater) + w.reliability*(1-t.Rel) + w.onRequest*float64(1-t.Avail)
}

func less(a, b *Ranked) bool {
	if a.key != b.key {
		return a.key < b.key
	}
	if a.Terms.Price != b.Terms.Price {
		return a.Terms.Price < b.Terms.Price
	}
	return a.ID < b.ID
}

// rankOffers ranks the offers of ONE variant: read each offer's terms for this search date,
// drop every offer another one beats on all terms, order the rest by effective price.
func rankOffers(offers []Offer, days float64, profile string) (shown, dominated []Ranked) {
	w := profiles[profile]
	rows := make([]Ranked, len(offers))
	for i := range offers {
		t := termsOf(&offers[i], days)
		eff := t.Price * (1.0 + penalty(&t, w))
		rows[i] = Ranked{Offer: offers[i], Terms: t, eff: eff, key: round(eff, 6)}
	}
	beatenBy := make([]int, len(rows))
	for i := range rows {
		beatenBy[i] = -1
		for j := range rows {
			if i != j && dominates(&rows[j].Terms, &rows[i].Terms) {
				if beatenBy[i] < 0 || rows[j].eff < rows[beatenBy[i]].eff {
					beatenBy[i] = j
				}
			}
		}
	}
	shown, dominated = []Ranked{}, []Ranked{}
	for i := range rows {
		if beatenBy[i] < 0 {
			shown = append(shown, rows[i])
		}
	}
	sort.SliceStable(shown, func(a, b int) bool { return less(&shown[a], &shown[b]) })
	cheapest, leadEff := math.Inf(1), 0.0
	for i := range shown {
		cheapest = math.Min(cheapest, shown[i].Terms.Price)
	}
	if len(shown) > 0 {
		leadEff = shown[0].eff
	}
	toWin := func(r *Ranked) *float64 {
		v := round(leadEff/(1.0+penalty(&r.Terms, w)), 2)
		return &v
	}
	var base *Terms // the cheapest offer shown; a dearer one is described by what it adds
	for i := range shown {
		if base == nil || shown[i].Terms.Price < base.Price {
			base = &shown[i].Terms
		}
	}
	for i := range shown {
		r := &shown[i]
		rank := i + 1
		r.Rank, r.Effective = &rank, round(r.eff, 2)
		t := &r.Terms
		if t.Price <= cheapest+1e-9 {
			r.Reason = "lowest price"
			if t.Flex == 1 {
				r.Reason += ", free cancellation"
			}
		} else {
			what := "alternative"
			switch {
			case t.Flex > base.Flex:
				what = "free cancellation"
			case t.Rel > base.Rel+relEps:
				what = "more reliable supplier"
			case t.PayLater > base.PayLater:
				what = "pay later"
			case t.Window > base.Window:
				what = "longer free cancellation"
			case t.Avail > base.Avail:
				what = "instant confirmation"
			}
			r.Reason = what + " for $" + money(t.Price-cheapest) + " more"
		}
		if i > 0 {
			r.PriceToWin = toWin(r)
		}
	}
	for i := range rows {
		if j := beatenBy[i]; j >= 0 {
			r := rows[i]
			by := rows[j].Supplier
			saving := r.Terms.Price - rows[j].Terms.Price
			why := "same price with better terms"
			if saving > 1e-9 {
				why = "$" + money(saving) + " cheaper with equal or better terms"
			}
			r.Effective, r.DominatedBy, r.PriceToWin = round(r.eff, 2), &by, toWin(&r)
			r.Reason = "dominated by " + by + ": " + why
			dominated = append(dominated, r)
		}
	}
	sort.SliceStable(dominated, func(a, b int) bool { return less(&dominated[a], &dominated[b]) })
	return shown, dominated
}

func rankProduct(p *Product, days float64, profile string) ([]RankedVariant, *RankedVariant) {
	out := make([]RankedVariant, len(p.Variants))
	for i := range p.Variants {
		v := &p.Variants[i]
		s, d := rankOffers(v.Offers, days, profile)
		out[i] = RankedVariant{ID: v.ID, Label: v.Label, Status: v.Status, Shown: s, Dominated: d}
	}
	var lead *RankedVariant
	pick := func(allowUnverified bool) {
		for i := range out {
			v := &out[i]
			if len(v.Shown) == 0 || (!allowUnverified && v.Status == "unverified") {
				continue
			}
			if lead == nil {
				lead = v
				continue
			}
			a, b := round(v.Shown[0].Effective, 6), round(lead.Shown[0].Effective, 6)
			if a < b || (a == b && v.ID < lead.ID) {
				lead = v
			}
		}
	}
	pick(false) // a card never leads with an option that is still in review, if it can help it
	if lead == nil {
		pick(true)
	}
	return out, lead
}

func median(xs []float64) float64 {
	s := append([]float64(nil), xs...)
	sort.Float64s(s)
	n := len(s)
	if n%2 == 1 {
		return s[n/2]
	}
	return (s[n/2-1] + s[n/2]) / 2.0
}

func clamp(x, lo, hi float64) float64 { return math.Min(math.Max(x, lo), hi) }

func makeCard(p *Product, days float64, profile string) *Card {
	variants, lv := rankProduct(p, days, profile)
	if lv == nil {
		return nil
	}
	w := cardWeights[profile]
	top := &lv.Shown[0]
	prices := make([]float64, 0, len(lv.Shown)+len(lv.Dominated))
	for i := range lv.Shown {
		prices = append(prices, lv.Shown[i].PriceUSD)
	}
	for i := range lv.Dominated {
		prices = append(prices, lv.Dominated[i].PriceUSD)
	}
	med, edge, highest := median(prices), 0.0, 0.0
	for _, x := range prices {
		highest = math.Max(highest, x)
	}
	if len(prices) >= 2 && med > 0 {
		edge = clamp((med-top.PriceUSD)/med, 0, 0.2) / 0.2
	}
	why := map[string]float64{
		"coverage": math.Min(float64(p.Suppliers), 4) / 4.0, "price": edge, "flex": float64(top.Terms.Flex),
		"reliability": clamp((top.Terms.Rel-0.85)/0.15, 0, 1), "content": p.Fill,
	}
	score, offers, unverified := 0.0, 0, 0
	for _, k := range cardOrder {
		score += w[k] * why[k]
	}
	for i := range variants {
		offers += len(variants[i].Shown) + len(variants[i].Dominated)
		if variants[i].Status == "unverified" {
			unverified++
		}
	}
	for k, v := range why {
		why[k] = round(v, 4)
	}
	return &Card{ID: p.ID, Name: p.Name, Vertical: p.Vertical, City: p.City, Category: p.Category, Star: p.Star,
		Suppliers: p.Suppliers, Variants: len(variants), Offers: offers, Unverified: unverified,
		Lead: Lead{VariantID: lv.ID, Label: lv.Label, Status: lv.Status, Supplier: top.Supplier, OfferID: top.ID,
			PriceUSD: top.PriceUSD, Effective: top.Effective, Flex: top.Terms.Flex, PayLater: top.Terms.PayLater,
			Reason: top.Reason, Offers: len(prices), Dominated: len(lv.Dominated), Highest: highest},
		Score: round(score, 6), Why: why}
}

func queryTokens(q string) []string {
	clean := strings.Map(func(r rune) rune {
		if (r >= 'a' && r <= 'z') || (r >= '0' && r <= '9') {
			return r
		}
		return ' '
	}, strings.ToLower(q))
	return strings.Fields(clean)
}

func matches(p *Product, tokens []string) bool {
	for _, t := range tokens {
		found := false
		for _, w := range p.Words {
			if strings.HasPrefix(w, t) {
				found = true
				break
			}
		}
		if !found {
			return false
		}
	}
	return true
}

func search(products []*Product, q string, days float64, profile, sortBy string, limit int) (int, []*Card) {
	tokens := queryTokens(q)
	cards := []*Card{}
	for _, p := range products {
		if matches(p, tokens) {
			if c := makeCard(p, days, profile); c != nil {
				cards = append(cards, c)
			}
		}
	}
	if sortBy == "price" {
		sort.SliceStable(cards, func(a, b int) bool {
			if cards[a].Lead.PriceUSD != cards[b].Lead.PriceUSD {
				return cards[a].Lead.PriceUSD < cards[b].Lead.PriceUSD
			}
			return cards[a].ID < cards[b].ID
		})
	} else {
		sort.SliceStable(cards, func(a, b int) bool {
			if cards[a].Score != cards[b].Score {
				return cards[a].Score > cards[b].Score
			}
			if cards[a].Name != cards[b].Name {
				return cards[a].Name < cards[b].Name
			}
			return cards[a].ID < cards[b].ID
		})
	}
	total := len(cards)
	if limit > 0 && len(cards) > limit {
		cards = cards[:limit]
	}
	return total, cards
}

// ---- snapshot -------------------------------------------------------------------------------

var current atomic.Pointer[Snapshot]

func load(path string) (*Snapshot, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	s := &Snapshot{}
	if err := json.Unmarshal(raw, s); err != nil {
		return nil, err
	}
	s.byPlace, s.byID, s.byOption = map[string][]*Product{}, map[string]*Product{}, map[string][2]int{}
	for i := range s.Products {
		p := &s.Products[i]
		key := p.Vertical + "|" + p.City
		s.byPlace[key] = append(s.byPlace[key], p)
		s.byID[p.ID] = p
		for j := range p.Variants {
			for k := range p.Variants[j].Offers {
				o := &p.Variants[j].Offers[k]
				s.byOption[o.Supplier+"|"+o.ID] = [2]int{i, j}
			}
		}
	}
	return s, nil
}

// ---- HTTP -----------------------------------------------------------------------------------

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func params(r *http.Request) (days float64, profile string, err error) {
	days, profile = 14, r.URL.Query().Get("profile")
	if profile == "" {
		profile = "balanced"
	}
	if _, ok := profiles[profile]; !ok {
		return 0, "", fmt.Errorf("unknown profile %q", profile)
	}
	if d := r.URL.Query().Get("days"); d != "" {
		days, err = strconv.ParseFloat(d, 64)
		if err != nil || days < 0 || days > 730 || math.IsNaN(days) {
			return 0, "", fmt.Errorf("days must be a number between 0 and 730")
		}
	}
	return days, profile, nil
}

func main() {
	snapshotPath := flag.String("snapshot", "data/catalog.json", "catalogue snapshot written by the offline job")
	addr := flag.String("addr", "127.0.0.1:8090", "listen address")
	bench := flag.Int("bench", 0, "run N searches per destination, print latency as JSON and exit")
	flag.Parse()

	s, err := load(*snapshotPath)
	if err != nil {
		log.Fatalf("cannot load snapshot: %v", err)
	}
	current.Store(s)
	if *bench > 0 {
		runBench(s, *bench)
		return
	}

	mux := http.NewServeMux()
	mux.HandleFunc("/healthz", func(w http.ResponseWriter, r *http.Request) {
		s := current.Load()
		writeJSON(w, 200, map[string]any{"ok": true, "version": s.Version, "products": len(s.Products), "options": len(s.byOption)})
	})
	mux.HandleFunc("/reload", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			writeJSON(w, 405, map[string]string{"error": "POST only"})
			return
		}
		next, err := load(*snapshotPath)
		if err != nil { // keep serving the old snapshot rather than fail
			writeJSON(w, 500, map[string]string{"error": err.Error()})
			return
		}
		current.Store(next)
		writeJSON(w, 200, map[string]any{"ok": true, "version": next.Version})
	})
	mux.HandleFunc("/search", func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		days, profile, err := params(r)
		if err != nil {
			writeJSON(w, 400, map[string]string{"error": err.Error()})
			return
		}
		q := r.URL.Query()
		limit, _ := strconv.Atoi(q.Get("limit"))
		if limit <= 0 || limit > 500 {
			limit = 50
		}
		s := current.Load()
		total, cards := search(s.byPlace[q.Get("vertical")+"|"+q.Get("city")], q.Get("q"), days, profile, q.Get("sort"), limit)
		w.Header().Set("X-Rank-Micros", strconv.FormatInt(time.Since(start).Microseconds(), 10))
		writeJSON(w, 200, map[string]any{"total": total, "cards": cards})
	})
	mux.HandleFunc("/product", func(w http.ResponseWriter, r *http.Request) {
		days, profile, err := params(r)
		if err != nil {
			writeJSON(w, 400, map[string]string{"error": err.Error()})
			return
		}
		p, ok := current.Load().byID[r.URL.Query().Get("id")]
		if !ok {
			writeJSON(w, 404, map[string]string{"error": "unknown product"})
			return
		}
		variants, lead := rankProduct(p, days, profile)
		var leadID *string
		if lead != nil {
			leadID = &lead.ID
		}
		writeJSON(w, 200, map[string]any{"variants": variants, "lead_variant": leadID})
	})
	// /rank is the live path: the search service posts the offers suppliers have just
	// returned; each is looked up in the catalogue, grouped by variant and ranked.
	mux.HandleFunc("/rank", func(w http.ResponseWriter, r *http.Request) {
		var body struct {
			Days    float64 `json:"days"`
			Profile string  `json:"profile"`
			Offers  []Offer `json:"offers"`
		}
		r.Body = http.MaxBytesReader(w, r.Body, 8<<20)
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			writeJSON(w, 400, map[string]string{"error": "invalid JSON body"})
			return
		}
		if _, ok := profiles[body.Profile]; !ok {
			body.Profile = "balanced"
		}
		s := current.Load()
		live := map[int]*Product{}
		order, unmatched := []int{}, []string{}
		for _, o := range body.Offers {
			at, ok := s.byOption[o.Supplier+"|"+o.ID]
			if !ok || o.PriceUSD <= 0 {
				unmatched = append(unmatched, o.Supplier+"|"+o.ID) // never seen: sold alone, queued for ingest
				continue
			}
			p, seen := live[at[0]]
			if !seen {
				src := &s.Products[at[0]]
				cp := *src
				cp.Variants = make([]Variant, len(src.Variants))
				for i := range src.Variants {
					cp.Variants[i] = Variant{ID: src.Variants[i].ID, Label: src.Variants[i].Label, Status: src.Variants[i].Status}
				}
				p = &cp
				live[at[0]] = p
				order = append(order, at[0])
			}
			if rel, ok := s.Reliability[o.Supplier]; ok {
				o.Reliability = rel
			} else if o.Reliability == 0 {
				o.Reliability = 0.95
			}
			p.Variants[at[1]].Offers = append(p.Variants[at[1]].Offers, o)
		}
		sort.Ints(order)
		type result struct {
			ID       string          `json:"id"`
			Name     string          `json:"name"`
			Lead     *string         `json:"lead_variant"`
			Variants []RankedVariant `json:"variants"`
		}
		out := []result{}
		for _, i := range order {
			variants, lead := rankProduct(live[i], body.Days, body.Profile)
			kept := variants[:0]
			for _, v := range variants {
				if len(v.Shown)+len(v.Dominated) > 0 {
					kept = append(kept, v)
				}
			}
			res := result{ID: live[i].ID, Name: live[i].Name, Variants: kept}
			if lead != nil {
				res.Lead = &lead.ID
			}
			out = append(out, res)
		}
		writeJSON(w, 200, map[string]any{"products": out, "unmatched": unmatched})
	})
	srv := &http.Server{Addr: *addr, Handler: mux, ReadHeaderTimeout: 5 * time.Second}
	log.Printf("samesame ranker: %d products, %d options, listening on %s", len(s.Products), len(s.byOption), *addr)
	log.Fatal(srv.ListenAndServe())
}

func runBench(s *Snapshot, n int) {
	type place struct {
		Place    string  `json:"place"`
		Products int     `json:"products"`
		Offers   int     `json:"offers"`
		P50      float64 `json:"p50_ms"`
		P95      float64 `json:"p95_ms"`
		P99      float64 `json:"p99_ms"`
		Max      float64 `json:"max_ms"`
	}
	names := []string{"price_first", "balanced", "flexible"}
	keys := make([]string, 0, len(s.byPlace))
	for k := range s.byPlace {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	out := []place{}
	for _, key := range keys {
		ps := s.byPlace[key]
		offers := 0
		for _, p := range ps {
			for i := range p.Variants {
				offers += len(p.Variants[i].Offers)
			}
		}
		lat := make([]float64, n)
		for i := 0; i < n; i++ {
			start := time.Now()
			search(ps, "", float64(1+i%60), names[i%3], "recommended", 50)
			lat[i] = float64(time.Since(start).Nanoseconds()) / 1e6
		}
		sort.Float64s(lat)
		q := func(p float64) float64 { return round(lat[int(math.Min(float64(n-1), p*float64(n)))], 4) }
		out = append(out, place{key, len(ps), offers, q(0.50), q(0.95), q(0.99), round(lat[n-1], 4)})
	}
	_ = json.NewEncoder(os.Stdout).Encode(map[string]any{"searches_per_place": n, "places": out})
}
