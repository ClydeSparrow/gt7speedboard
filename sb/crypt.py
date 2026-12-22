from Crypto.Cipher import Salsa20

MAGIC = 0x47375330
# IV XOR constant per packet type, chosen by datagram size (heartbeat A / B / ~).
# Source: upstream GT7TelemetryReceiver::decrypt(). All three verified against real packets.
IV_XOR_A = 0xDEADBEAF
IV_XOR_B = 0xDEADBEEF
IV_XOR_TILDE = 0x55FABB4F
PACKET_SIZE_A = 296
PACKET_SIZE_B = 316
PACKET_SIZE_TILDE = 344
IV_XOR_BY_SIZE = {PACKET_SIZE_A: IV_XOR_A, PACKET_SIZE_B: IV_XOR_B, PACKET_SIZE_TILDE: IV_XOR_TILDE}

def salsa20_dec(dat):
    KEY = b'Simulator Interface Packet GT7 ver 0.0'
    # Seed IV is always located here
    oiv = dat[0x40:0x44]
    iv1 = int.from_bytes(oiv, byteorder='little')
    # Notice DEADBEAF, not DEADBEEF (for 296-byte packets)
    iv2 = iv1 ^ IV_XOR_BY_SIZE.get(len(dat), IV_XOR_A)
    IV = bytearray()
    IV.extend(iv2.to_bytes(4, 'little'))
    IV.extend(iv1.to_bytes(4, 'little'))
    cipher = Salsa20.new(key=KEY[0:32], nonce=bytes(IV))
    ddata = cipher.decrypt(dat)
    magic = int.from_bytes(ddata[0:4], byteorder='little')
    if magic != MAGIC:
        return bytearray(b'')
    return ddata

def salsa20_enc(dat, iv1):
    KEY = b'Simulator Interface Packet GT7 ver 0.0'
    # Seed IV is always located here
    oiv = iv1.to_bytes(4, 'little')
    iv1 = int.from_bytes(oiv, byteorder='little')
    iv2 = iv1 ^ IV_XOR_BY_SIZE.get(len(dat), IV_XOR_A)
    IV = bytearray()
    IV.extend(iv2.to_bytes(4, 'little'))
    IV.extend(iv1.to_bytes(4, 'little'))
    dat[0:4] = 0x47375330.to_bytes(4, 'little')
    cipher = Salsa20.new(key=KEY[0:32], nonce=bytes(IV))
    ddata = bytearray(cipher.encrypt(bytes(dat)))
    ddata[0x40:0x44] = oiv
    return ddata

