// Componentes no padrão shadcn/ui, restritos aos usados e sem Radix: nenhum estilo inline, compatível com a CSP.
import { cva, type VariantProps } from 'class-variance-authority'
import { clsx, type ClassValue } from 'clsx'
import type { ComponentProps } from 'react'
import { twMerge } from 'tailwind-merge'
import type { Status } from '../contract'

const cn = (...inputs: ClassValue[]) => twMerge(clsx(inputs))

const focus = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary'

const button = cva(
  `inline-flex h-10 cursor-pointer items-center justify-center rounded-md px-4 text-sm font-medium disabled:cursor-not-allowed disabled:opacity-50 ${focus}`,
  {
    variants: {
      variant: {
        default: 'bg-primary text-primary-foreground hover:opacity-90',
        outline: 'border border-border bg-card hover:border-muted',
      },
    },
    defaultVariants: { variant: 'default' },
  },
)

export const Button = ({
  className,
  variant,
  type = 'button',
  ...props
}: ComponentProps<'button'> & VariantProps<typeof button>) => (
  <button type={type} className={cn(button({ variant }), className)} {...props} />
)

export const Input = ({ className, ...props }: ComponentProps<'input'>) => (
  <input
    className={cn(`h-10 w-full rounded-md border border-border bg-card px-3 text-base ${focus}`, className)}
    {...props}
  />
)

export const Card = ({ className, ...props }: ComponentProps<'section'>) => (
  <section className={cn('rounded-lg border border-border bg-card p-5', className)} {...props} />
)

const alert = cva('rounded-md border px-4 py-3 text-sm', {
  variants: {
    tone: {
      info: 'border-border text-foreground',
      success: 'border-success text-success',
      warning: 'border-warning text-warning',
      danger: 'border-danger text-danger',
    },
  },
  defaultVariants: { tone: 'info' },
})

export const Alert = ({
  className,
  tone,
  ...props
}: ComponentProps<'div'> & VariantProps<typeof alert>) => (
  <div
    role={tone === 'danger' || tone === 'warning' ? 'alert' : 'status'}
    className={cn(alert({ tone }), className)}
    {...props}
  />
)

export const STATUS_LABEL: Record<Status, string> = {
  CREATED: 'Criada',
  IN_TRANSIT: 'Em trânsito',
  DELIVERED: 'Entregue',
}

const STATUS_TONE: Record<Status, string> = {
  CREATED: 'border-muted text-muted',
  IN_TRANSIT: 'border-warning text-warning',
  DELIVERED: 'border-success text-success',
}

export const StatusBadge = ({ status }: { status: Status }) => (
  <span className={cn('inline-block rounded-full border px-2.5 py-0.5 text-xs font-medium', STATUS_TONE[status])}>
    {STATUS_LABEL[status]}
  </span>
)
