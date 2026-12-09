package main

import (
	"net/netip"
	"testing"
)

func TestPublicAddr(t *testing.T) {
	for addr, want := range map[string]bool{
		"8.8.8.8": true, "142.250.180.14": true, "2a00:1450:4009::1": true,
		"127.0.0.1": false, "10.68.0.2": false, "192.168.122.69": false, "172.17.0.1": false,
		"100.79.110.74": false, "169.254.169.254": false, "0.0.0.0": false, "0.1.2.3": false,
		"::1": false, "fd7a:115c:a1e0::1": false, "fe80::1": false, "::ffff:127.0.0.1": false,
		"224.0.0.1": false,
	} {
		if got := publicAddr(netip.MustParseAddr(addr)); got != want {
			t.Errorf("publicAddr(%s) = %v, want %v", addr, got, want)
		}
	}
}

func TestDialPublicRefusesLoopback(t *testing.T) {
	if c, err := dialPublic("127.0.0.1:22"); err == nil {
		c.Close()
		t.Fatal("dial to loopback succeeded")
	}
	if c, err := dialPublic("localhost:22"); err == nil {
		c.Close()
		t.Fatal("dial to localhost succeeded")
	}
}
