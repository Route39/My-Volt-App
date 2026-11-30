import { useState } from "react";
import { Pencil } from "lucide-react";
import { Button } from "@/components/ui/button";
import { PaymentDialog } from "@/components/PaymentDialog";

export function EditTxnDialog({ t, onSaved }) {
  const [open, setOpen] = useState(false);
  const driver = t?.driver || {
    id: t?.driver_id,
    name: t?.driver_name,
    driver_code: t?.driver_code,
    daily_rent: t?.amount,
    current_vehicle_id: t?.vehicle_id,
    vehicle_no: t?.vehicle_no,
  };

  return (
    <>
      <Button variant="outline" className="w-full" onClick={() => setOpen(true)} data-testid="edit-payment-btn">
        <Pencil className="mr-1.5 h-4 w-4" />Edit Payment
      </Button>
      <PaymentDialog
        open={open}
        onOpenChange={setOpen}
        mode="edit"
        driver={driver}
        date={t?.payment_date}
        txn={t}
        onDone={(updated) => onSaved?.(updated)}
      />
    </>
  );
}
