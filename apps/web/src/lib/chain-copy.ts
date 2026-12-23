/**
 * Reads the copy of a pass straight from Solana, without our own service. Loaded only when somebody asks for it
 * (components/chain-copy.tsx), so the pass page itself carries no chain code.
 */
import { PDA_SEEDS, hexToBytes } from "@flaconvault/proof";
import { Connection, PublicKey } from "@solana/web3.js";
import { PROGRAM_ID, SOLANA_RPC } from "./config";
import { decodePassportAccount, type ChainPassport } from "./format";

/** The pass account at the address derived from the serial hash; `copy` is null when there is none. */
export async function readChainCopy(serialHashHex: string): Promise<{ address: string; copy: ChainPassport | null }> {
  const programId = new PublicKey(PROGRAM_ID);
  const [address] = PublicKey.findProgramAddressSync([new TextEncoder().encode(PDA_SEEDS.passport), hexToBytes(serialHashHex)], programId);
  const info = await new Connection(SOLANA_RPC, "confirmed").getAccountInfo(address);
  return { address: address.toBase58(), copy: info && info.owner.equals(programId) ? decodePassportAccount(new Uint8Array(info.data)) : null };
}
