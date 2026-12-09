package main

import (
	"fmt"
	"net"
	"net/netip"
	"syscall"
	"time"
)

// The relay dials whatever the client names, so without a guard anyone holding
// the client credentials could reach services that trust the relay host's own
// network: its loopback, LAN, docker bridges and tailnet. The check runs on the
// address actually being connected to (after DNS), so a public name that
// resolves to a private address is refused too.

var cgnat = netip.MustParsePrefix("100.64.0.0/10") // Tailscale and carrier NAT

func publicAddr(a netip.Addr) bool {
	a = a.Unmap()
	switch {
	case !a.IsValid(), a.IsUnspecified(), a.IsLoopback(), a.IsPrivate(),
		a.IsLinkLocalUnicast(), a.IsLinkLocalMulticast(), a.IsMulticast(),
		a.IsInterfaceLocalMulticast():
		return false
	case a.Is4() && (cgnat.Contains(a) || a.As4()[0] == 0):
		return false
	}
	return true
}

var guardedDialer = &net.Dialer{
	Timeout: 15 * time.Second,
	Control: func(network, address string, _ syscall.RawConn) error {
		ap, err := netip.ParseAddrPort(address)
		if err != nil {
			return err
		}
		if !publicAddr(ap.Addr()) {
			return fmt.Errorf("refusing non-public destination %s", ap.Addr())
		}
		return nil
	},
}

// dialPublic dials a TCP target, refusing loopback, private, link-local and
// CGNAT destinations.
func dialPublic(target string) (net.Conn, error) {
	return guardedDialer.Dial("tcp", target)
}
