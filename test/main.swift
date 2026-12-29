import Foundation
// Bilgisayardaki programın ürettiği gerçek paket burada açılabiliyor mu?
let k = Kilit(kod: "ABCDEFGHJKMNPQRSTUVW")
precondition(k.konu == "rf78c501952080f50ba236387d", "konu farklı: " + k.konu)
let v = "AQABAgMEBQYHCAkKCwwNDg9eVVXP8JubycquTmtswDw+huWno2Gbt+qZPnkp/LCoXg6lFtSeG4pIV1bALZltHTR9AhTgyfoMRFBgAP3+btTp"
precondition(k.ac(yon: 1, v) == "{\"pc\":\"Ev ğüşİ\",\"t\":1234567890}", "paket açılamadı")
precondition(k.ac(yon: 2, v) == nil && k.ac(yon: 1, String(v.dropLast(4)) + "AAAA") == nil && Kilit(kod: "BBCDEFGHJKMNPQRSTUVW").ac(yon: 1, v) == nil, "bozuk paket kabul edildi")
let g = k.kapat(yon: 2, "{\"t\":1798541000000}")!
precondition(k.ac(yon: 2, g) == "{\"t\":1798541000000}")
let j = "{\"v\":1,\"t\":1798541000,\"pc\":\"Ev\",\"g\":1,\"l\":\"x\",\"r\":70,\"c\":50,\"s\":[{\"k\":\"Mia\",\"i\":\"0-A\",\"n\":\"Roney\",\"d\":4,\"x\":\"Oyunda\",\"b\":1798540000,\"u\":900,\"f\":0,\"p\":[1,20]},{\"k\":\"Mia\",\"i\":\"0-B\",\"n\":\"\",\"d\":0,\"x\":\"Kapalı\",\"u\":0,\"f\":0,\"p\":[]}],\"e\":[[1798540000,\"düştü\",\"k\"]]}"
let d = try JSONDecoder().decode(Durum.self, from: Data(j.utf8))
precondition(d.s.count == 2 && d.s[1].b == nil && d.e[0].tur == "k")
let d2 = try JSONDecoder().decode(Durum.self, from: JSONEncoder().encode(d))
precondition(d2 == d)
precondition(Kilit.temiz("roneyfarm://esle?k=ABCDEFGHJKMNPQRSTUVW") == "ABCDEFGHJKMNPQRSTUVW" && Kilit.temiz("abcdefghjk mnpqrstuvw") == "ABCDEFGHJKMNPQRSTUVW" && Kilit.temiz("x") == nil)
print("TELEFON-PAKET " + g)
print("TEST TAMAM")
