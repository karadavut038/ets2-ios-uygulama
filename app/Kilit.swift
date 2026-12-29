import Foundation
import CryptoKit
import CommonCrypto

/// Bilgisayarla aynı kod: veri telefona şifreli gelir, sadece eşleştirme kodunu bilen açar.
struct Kilit {
    let konu: String
    private let sifre: Data
    private let imza: SymmetricKey

    init(kod: String) {
        func h(_ s: String) -> Data { Data(SHA256.hash(data: Data((s + kod).utf8))) }
        konu = "rf" + String(h("konu").map { String(format: "%02x", $0) }.joined().prefix(24))
        sifre = h("sifre")
        imza = SymmetricKey(data: h("imza"))
    }

    static func temiz(_ s: String) -> String? {
        var t = s.trimmingCharacters(in: .whitespacesAndNewlines)
        if let r = t.range(of: "k=") { t = String(t[r.upperBound...]) }
        t = t.uppercased().filter { $0.isASCII && ($0.isLetter || $0.isNumber) }
        return t.count == 20 ? t : nil
    }

    private func aes(_ op: Int, _ d: Data, _ iv: Data) -> Data? {
        var out = [UInt8](repeating: 0, count: d.count + kCCBlockSizeAES128)
        let cap = out.count
        var n = 0
        let st = sifre.withUnsafeBytes { k in iv.withUnsafeBytes { v in d.withUnsafeBytes { p in
            CCCrypt(CCOperation(op), CCAlgorithm(kCCAlgorithmAES), CCOptions(kCCOptionPKCS7Padding), k.baseAddress, kCCKeySizeAES256, v.baseAddress, p.baseAddress, d.count, &out, cap, &n)
        } } }
        return st == Int32(kCCSuccess) ? Data(out.prefix(n)) : nil
    }

    func kapat(yon: UInt8, _ metin: String) -> String? {
        guard let z = try? (Data(metin.utf8) as NSData).compressed(using: .zlib) as Data else { return nil }
        let iv = Data((0..<16).map { _ in UInt8.random(in: 0...255) })
        guard let c = aes(kCCEncrypt, z, iv) else { return nil }
        var o = Data([yon]); o.append(iv); o.append(c)
        o.append(Data(HMAC<SHA256>.authenticationCode(for: o, using: imza)).prefix(16))
        return o.base64EncodedString()
    }

    func ac(yon: UInt8, _ b64: String) -> String? {
        guard let d = Data(base64Encoded: b64) else { return nil }
        let b = [UInt8](d)
        guard b.count >= 49, b[0] == yon else { return nil }
        let govde = Data(b[0..<(b.count - 16)])
        let dogru = [UInt8](Data(HMAC<SHA256>.authenticationCode(for: govde, using: imza)).prefix(16))
        var fark: UInt8 = 0
        for i in 0..<16 { fark |= dogru[i] ^ b[b.count - 16 + i] }
        guard fark == 0, let z = aes(kCCDecrypt, Data(b[17..<(b.count - 16)]), Data(b[1..<17])),
              let t = try? (z as NSData).decompressed(using: .zlib) as Data else { return nil }
        return String(data: t, encoding: .utf8)
    }
}
