import { CircleAlert, CircleCheck, Info, LoaderCircle, TriangleAlert } from "lucide-react";
import { Toaster as Sonner, type ToasterProps } from "sonner";

// shadcn/ui Sonner wrapper, themed for Horizon (dark, gold accent).
const Toaster = ({ ...props }: ToasterProps) => (
  <Sonner
    theme="dark"
    position="bottom-right"
    closeButton
    visibleToasts={4}
    offset={18}
    mobileOffset={13}
    icons={{
      success: <CircleCheck className="h-4 w-4" />,
      info: <Info className="h-4 w-4" />,
      warning: <TriangleAlert className="h-4 w-4" />,
      error: <CircleAlert className="h-4 w-4" />,
      loading: <LoaderCircle className="h-4 w-4 animate-spin" />,
    }}
    toastOptions={{
      duration: 3600,
      classNames: {
        toast: "horizon-toast",
        title: "horizon-toast-title",
        closeButton: "horizon-toast-close",
      },
    }}
    {...props}
  />
);

export { Toaster };
