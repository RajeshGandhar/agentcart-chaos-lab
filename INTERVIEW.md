# Interview notes (Hinglish)

## Ek minute mein project

AI agents ab dukaan se khud khareed sakte hain. UCP batata hai checkout ke messages kaise honge, AP2 batata hai ki user ne paise dene ki permission kaise sign ki. Official tests messages ka shape dekhte hain. Mera
sawaal alag tha: **agar beech mein reply kho jaye, price badal jaye, ya shop jhooth bole, to paise ka kya hoga?**

Maine ek shop, ek payment provider (test money) aur ek buyer agent banaya. Unke beech mein jaan-boojh kar gadbad daali. Har run ke baad paanch money rules check hote hain. Rule toota to system sabse chhoti story dhoondhta hai, aur
sirf signed records dekh kar batata hai ki galti kiski thi.

**Main result:** shop mein 7 money bugs daale. Official suite ne 1 pakda, is lab ne 7. Saath mein yeh bhi bolna: suite ka kaam yeh hai hi nahi, isliye yeh suite ki burai nahi hai, ek khaali jagah hai.

## Kaise kaam karta hai

1. **Parties** (`shop.py`, `psp.py`, `agent.py`): har party ek Python generator hai. Woh bolti hai "yeh call bhejo", "itna ruko". Usko pata nahi ki neeche simulator hai ya asli HTTP.
2. **Do drivers:** `sim.py` virtual time mein hazaaron runs karta hai. `net.py` wahi code alag-alag processes mein HTTP par chalata hai.
3. **Faults** (`faults.py`): har fault ka pata ek label hai, jaise `p1:charge:2:q` = purchase p1, doosra charge message, request wali side.
4. **Rules** (`rules.py`): asli ledger dekh kar paanch rules check karta hai. Yeh referee hai.
5. **Explorer aur shrinker:** seed se schedules bante hain. Fail hua to ek-ek event hata kar dekhte hain ki failure abhi bhi aata hai ya nahi.
6. **Judge** (`verdict.py`): isko ledger ya fault list nahi milti. Sirf signed messages, signed bank statement aur public keys milti hain.

## Paanch sabse mushkil decisions

1. **Ek code, do drivers.** Sirf asli processes hote to runs slow hote aur exact replay nahi hota. Sirf simulator hota to log poochte "asli mein chalega?" Isliye party code ek hi hai, aur test same stories dono mein chala kar compare karta hai.
2. **Fault ko label se pakadna, time se nahi.** Agar fault "500 ms par" hota, to ek event hatate hi sab khisak jata aur shrinking toot jati. Label ka matlab event hatane ke baad bhi wahi rehta hai.
3. **"Sach" kaise define karein?** Truth counterfactual hai: us party ko theek kar do; agar failure gayab ho gaya to galti uski thi. Judge ko yeh kabhi nahi dikhta.
4. **Apni copy saboot nahi hai.** Shop ke paas apna signed refund request hai, iska matlab sirf itna ki usne likha. Provider ko mila ya nahi, yeh tab pata chalta hai jab provider ke paas bhi woh record ho. Yeh galti pehle judge mein thi; naye bugs ne pakdi.
5. **Achhe score par rukna nahi.** 300 mein 298 sahi aaya, par woh unhi 15 bugs par tha jinke saath judge bana. Isliye judge ke baad naye bugs likhe. Pehla score 85.7% aur 70.0% aaya. Dono README mein hain.

## Gyarah sawaal aur jawab

**1. Idempotency key kya hai, aur yahan kyun zaroori hai?**
Request ke saath ek unique key. Reply kho gaya to shop wahi key ke saath dobara poochta hai, aur provider purana jawab deta hai, naya charge nahi karta. Bug `shop_new_key_on_retry` mein key har baar nayi hai, isliye double charge hota hai.

**2. Reply nahi aaya to payment hua ya nahi?**
Pata nahi. Yehi asli problem hai. Sahi shop na "fail" bolta hai na "success"; checkout ko `complete_in_progress` rakhta hai aur background mein same key se poochta rehta hai.

**3. Mandate kya hota hai?**
User ka signed permission. Open mandate mein limit hoti hai (kya, kitne tak, kab tak). Agent phir usi ke andar ek closed mandate sign karta hai, exact checkout ke liye. Dono ek hash se jude hote hain.

**4. Shrinker sabse chhoti story guarantee karta hai?**
Nahi. Guarantee yeh hai ki result mein se koi ek event hatao to failure chala jata hai (1-minimal). Isse chhoti koi bilkul alag story ho sakti hai.

**5. Simulator deterministic kaise hai?**
Time virtual hai, randomness seed se aati hai, signature ka nonce fixed hai (RFC 6979). Check 3 mein 20 alag Python processes har message aur charge ka hash compare karte hain.

**6. Judge cheat to nahi kar raha?**
Usko ek JSON file milti hai. Ek test uske imports dekhta hai: simulator, rules aur ledger tak uski pahunch nahi hai. Kabhi evidence chhupaya jata hai, kabhi badla jata hai, kabhi records gayab hote hain.

**7. Judge kahan fail hota hai?**
Do jagah. Pehli: records kho jayein to galat party ka naam aa sakta hai. 300 mein 2 misses hain, aur ek mein begunaah shop ka naam bhi aaya. Doosri: jab shop ek payment par do orders bana le aur pehle ke baare mein kisi ko na bataye. Koi signed record hi nahi hai, to judge kisi ka naam nahi leta. 40 mein 0. Andaza lagane se score badhta, par galat hota.

**8. Mandate ko sirf ek baar use karne do, to problem khatam?**
Nahi, maine naapa. 15 mein se koi bug poori tarah harmless nahi hua. Repeat wala bug 115 se 4 failures par aaya, par refund wale bugs par koi asar nahi. File: `results/single_use.json`.

**9. Conformance suite mein 172 mein sirf 88 kyun?**
0 fail hue. 84 chale hi nahi, zyada tar isliye ki shop cart, account linking, payment terms ya MCP offer nahi karta. Har ek ka reason `results/conformance.json` mein hai. Yeh bhi bolna: suite hamara AP2 part test nahi karta; uske liye official AP2 SDK use kiya.

**10. Asli duniya mein kitna kaam ka hai?**
Abhi early hai. aiscan.site ke survey mein 30 stores mein se 21 ke paas UCP profile tha aur AP2 kisi ke paas nahi. Maine kisi live shop ko touch nahi kiya. Bugs maine khud daale hain, asli incidents se nahi liye. Aur project Claude Code se bana hai; yeh chhupana nahi.

**11. Kahin seed aisa to nahi chuna jisme sab bugs mil jaate hain?**
Yeh sawaal review mein utha. Isliye ek alag script hai, `scripts/other_seeds.py`. Woh paanch aise seeds leti hai jo repo mein kahin aur use nahi hue, aur pandrah ke pandrah bugs dobara dhoondhti hai. Har search mein bug mila, aur sabse lambi story 4 events ki rahi. Bina bug wale system mein un seeds par bhi koi rule nahi toota. Result `results/other_seeds.json` mein hai. Yeh acceptance check nahi hai, bas ek extra saboot hai.

## Demo mein live badalne wali teen cheezein

Pehle ek normal run dikhao: `python -m agentcart explore --count 3000`. Result: 0 broke a money rule. Har change ke baad `git checkout agentcart` se wapas lao.

1. **Shop ko jaldi haar maanne do.** `agentcart/shop.py` mein `BACKGROUND_TRIES = 30` ko `1` karo aur wahi command chalao. Ab refund ya payment ka jawab kho jaye to shop bhool jata hai. Mere run mein 3000 mein se 8 schedules fail hue.
2. **Provider ko strict banao.** `python -m agentcart explore --count 3000 --bug shop_new_key_on_retry` chalao: 241 failures, `charged_twice` ke saath. Phir `agentcart/psp.py` mein `one_mandate_one_charge: bool = False` ko `True` karo. `charged_twice` zero ho
   jata hai, par 178 failures bachte hain: paisa gaya, order nahi mila. Yahi point hai: ek guard kaafi nahi.
3. **Judge ko bhola banao.** `agentcart/verdict.py` mein `record.received |= item["holder"] != signer` ko `record.received = True` karo, yaani apni copy ko bhi saboot maan lo. `python scripts/score_judge.py demo unseen2 102 100` ka score 80 se 70 par aa jata hai.
   Baad mein `results/judge/demo.json` delete kar dena.
