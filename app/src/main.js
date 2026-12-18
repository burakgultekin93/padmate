// Uygulamaya ozel kopru: titresim ve QR okuyucu (native)
import { Haptics, ImpactStyle } from '@capacitor/haptics';
import { CapacitorBarcodeScanner, CapacitorBarcodeScannerTypeHint } from '@capacitor/barcode-scanner';

window.PM = {
  haptic() { Haptics.impact({ style: ImpactStyle.Light }).catch(() => {}); },
  async scan() {
    const r = await CapacitorBarcodeScanner.scanBarcode({ hint: CapacitorBarcodeScannerTypeHint.QR_CODE });
    return r && r.ScanResult;
  }
};
